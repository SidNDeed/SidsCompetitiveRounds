"""
Pydantic schemas for API request and response validation.
These define the JSON shape of data going in and out of the API.
"""

import copy
import functools
import types
import typing
from datetime import datetime
from typing import Annotated, Any, ClassVar
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_serializer, model_validator
from pydantic import PrivateAttr, TypeAdapter, ValidationError, WrapValidator, create_model   # own line: the line above is in every request model's route fingerprint

import log_redaction as _schema_logred   # the credential rule (standard library only); BugReportRequest applies it before its clamps
import storable_text as _schema_stx   # ZERO-BYTE-2's cleaning (standard library only at import); BugReportRequest applies it first
import logging as _schema_logging
import re as _schema_re

_schema_log = _schema_logging.getLogger("scr.schemas")


# ── Sample streams: ONE parse rule (SR-CEIL) ───────────────────────────────
# THE rule lives in sample_rule.py (standard library only, so the Discord bot
# loads the same file); see its docstring. This module re-exports it under the
# names the api has always used, and adds the intake / output wrappers.
from sample_rule import (SAMPLE_VALUE_MIN, SAMPLE_VALUE_MAX, SAMPLE_DIALECT, sample_part,  # noqa: E402,F401
                         sample_tokens, sample_rows, sample_arity, sample_field_arity, sample_values,
                         block_is_v2, ffa_score_events)

# The form of an ordinary stream, by its part count: every part has at most nine
# digits, so it lies inside 32 bits whatever it is. sample_rows decides on every
# other stream; the answer is the same both ways.
_RECORDED_FORMS = {n: _schema_re.compile("(?:v2[|])?" + t + "(?:," + t + ")*")
                   for n, t in ((n, ":".join(["-?[0-9]{1,9}"] * n)) for n in (1, 2, 3))}


def sample_stream_over_ceiling(csv, arity=None):
    """True when the stream is not recorded under the rule: it fails, it has
    no samples, or `arity` is given and its tokens carry another number of
    parts. (The name is kept from the first pass.)"""
    form = _RECORDED_FORMS.get(arity)
    if form is not None and isinstance(csv, str) and form.fullmatch(csv):
        return False
    rows = sample_rows(csv)
    return not rows or (arity is not None and len(rows[0]) != arity)


def sample_stream_out(csv, arity=None):
    """THE wrapper every path that reads a stored stream calls: the stream as
    stored when it is recorded under the rule, else None."""
    return None if sample_stream_over_ceiling(csv, arity) else csv


def ffa_timeline_out(timeline):
    """The FFA scoring timeline when it has events and passes its rule, else None."""
    return timeline if ffa_score_events(timeline) else None


def _field_max_length(cls, name):
    """The max_length bound of a model field, or None."""
    finfo = cls.model_fields.get(name)
    for m in (getattr(finfo, "metadata", ()) or ()):
        n = getattr(m, "max_length", None)
        if n is not None:
            return n
    return None


def _sample_stream_ceiling(cls, v, info):
    """Field validator (mode="before") on every sample-stream field of the
    match report models: a stream that fails the rule, or is longer than the
    field's max_length, is stored as NULL ("not recorded") and the report
    around it is accepted. It runs BEFORE the field's own length constraint,
    so the length check can never refuse a stream this rule would discard.
    Refusing the report instead would cost the match result: the opp_* streams
    are the peer's own property strings, which the reporter forwards unparsed,
    and the client deletes a report answered 422. A value that is not a
    string (a number, a list, an object) is stored as NULL too, never handed
    to the type check: a stream is text or it is not recorded."""
    if v is None:
        return None
    if not isinstance(v, str):
        _schema_log.debug("[SAMPLE-CEILING] %s is not text; stored as not recorded", info.field_name)
        return None
    cap = _field_max_length(cls, info.field_name)
    if (cap is not None and len(v) > cap) or sample_stream_over_ceiling(v, sample_field_arity(info.field_name)):
        _schema_log.debug("[SAMPLE-CEILING] %s failed the sample rule; stored as not recorded",
                          info.field_name)
        return None
    return v


def _ffa_timeline_rule(cls, v, info):
    """Field validator (mode="before") on FfaMatchReport.timeline: a timeline
    with a token outside its grammar, or longer than the field's max_length,
    is stored as NULL; the report is accepted. A value that is not a string
    is stored as NULL as well."""
    if v is None:
        return None
    if not isinstance(v, str):
        _schema_log.debug("[SAMPLE-CEILING] %s is not text; stored as not recorded", info.field_name)
        return None
    cap = _field_max_length(cls, info.field_name)
    if (cap is not None and len(v) > cap) or not ffa_score_events(v):
        _schema_log.debug("[SAMPLE-CEILING] %s failed the FFA token rule; stored as not recorded",
                          info.field_name)
        return None
    return v


# The stored-stream keys of a telemetry row (team_match_telemetry,
# ffa_match_players, a match side) and the reader that applies the rule to
# each: streams_out(row) is the dict a path returns.
TELEMETRY_STREAM_KEYS = ("fps_timeline", "ping_timeline", "hit_timeline", "block_timeline",
                         "damage_timeline", "damage_dealt_timeline", "kill_timeline")


def streams_out(row):
    """A copy of a telemetry row mapping with every TELEMETRY_STREAM_KEYS value
    read under the rule with its field's part count (a failing stream is None)."""
    out = dict(row)
    for k in TELEMETRY_STREAM_KEYS:
        if k in out:
            out[k] = sample_stream_out(out[k], sample_field_arity(k))
    return out


def _stream_out_rule(v, info):
    """Field validator on the response models' stream fields: a stored stream
    that fails the rule is returned as None (absent)."""
    return sample_stream_out(v, sample_field_arity(info.field_name))


# The sample-stream fields of each request model (the validators below take
# these lists) and their union, which sample_ceiling_applied walks.
MATCH_SAMPLE_FIELDS = ("local_fps_timeline", "opp_fps_timeline", "local_ping_timeline", "opp_ping_timeline",
                       "local_hit_timeline", "opp_hit_timeline", "local_block_timeline", "opp_block_timeline",
                       "local_damage_timeline", "opp_damage_timeline", "point_times", "point_timeline",
                       "local_macro_timeline", "opp_macro_timeline")
TEAM_SAMPLE_FIELDS = ("fps_timeline", "ping_timeline", "hit_timeline", "block_timeline", "damage_dealt_timeline",
                      "kill_timeline")
POINT_SAMPLE_FIELDS = ("point_timeline", "point_times")   # the 2v2 and 1v2 reports'; the 1v1 pair is in MATCH_SAMPLE_FIELDS
OVT_SAMPLE_FIELDS = ("solo_damage_timeline", "duo_a_damage_timeline", "duo_b_damage_timeline")
FFA_SAMPLE_FIELDS = ("kill_timeline", "damage_dealt_timeline")
SAMPLE_STREAM_FIELDS = frozenset(MATCH_SAMPLE_FIELDS + TEAM_SAMPLE_FIELDS + OVT_SAMPLE_FIELDS + FFA_SAMPLE_FIELDS)


def sample_ceiling_applied(obj):
    """A decoded report payload (dicts, lists, scalars) as the request models
    would store it today: every SAMPLE_STREAM_FIELDS key whose string value
    fails the rule, and an FFA "timeline" that fails its token rule, reads
    None; everything else is returned as it is. report_as_stored falls back
    to it for a payload that no report model takes."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in SAMPLE_STREAM_FIELDS and v is not None and (not isinstance(v, str) or sample_stream_over_ceiling(v, sample_field_arity(k))):
                out[k] = None
            elif k == "timeline" and v is not None and not ffa_score_events(v):
                out[k] = None
            else:
                out[k] = sample_ceiling_applied(v)
        return out
    if isinstance(obj, list):
        return [sample_ceiling_applied(v) for v in obj]
    return obj


# ── Scalars the mod sends: NEVER refuse an advisory number (SR-CEIL6) ───────
# Every OPTIONAL numeric field (default None) of every report model, nested
# models included, is checked BEFORE type coercion by null_scalars_over_bound:
# a value of the wrong type (text, a list, a bool), a non-integer for an
# integer field, a non-finite float, or a value outside the field's bound
# (an int field with no upper bound is held to the 32-bit range) is stored
# as NULL ("not recorded") and logged; the report is accepted. The fields
# that decide a result keep their refusal: every REQUIRED field, every
# numeric field with a non-None default (scores, slots, kills, self_lag,
# RESULT_FIELDS names them), and game_points_at_leave (SCALAR_REFUSAL_KEPT):
# on a left_early entry it decides whether the player is rated, so a
# malformed one is refused there; on any other entry the settlement discards
# it, so null_unused_leave_figure drops a malformed one before the type checks.
SCALAR_REFUSAL_KEPT = frozenset({"game_points_at_leave"})
RESULT_FIELDS = frozenset({"p1_points_total", "p2_points_total", "t1_points_total", "t2_points_total",
                           "solo_points_total", "duo_points_total", "slot", "rounds_won", "points_total",
                           "kills", "self_lag"})
# The two counts of one rate, (numerator, denominator), by the stem of the
# field name: hits of shots, successful of activated blocks, key presses of
# active seconds. Each pair feeds a lifetime rate or a stored per-game one,
# and one half without the other makes that rate wrong, so when either half
# is refused BOTH are stored as NULL. Damage and match_duration are not a
# pair here: the duration belongs to the whole game, and every DPS query
# sums both under one filter that needs both.
RATE_PAIR_STEMS = (("bullets_hit", "bullets_fired"), ("blocks_successful", "blocks_activated"),
                   ("keys_pressed", "active_seconds"))
INT_FIELD_MIN = -2_147_483_648
INT_FIELD_MAX = 2_147_483_647


def _numeric_bounds(finfo):
    lo = hi = None
    for m in getattr(finfo, "metadata", ()) or ():
        for attr, kind in (("ge", "lo"), ("gt", "lo"), ("le", "hi"), ("lt", "hi")):
            val = getattr(m, attr, None)
            if val is None:
                continue
            if kind == "lo":
                lo = (attr, val)
            else:
                hi = (attr, val)
    return lo, hi


def _outside(value, lo, hi):
    if lo is not None and (value < lo[1] if lo[0] == "ge" else value <= lo[1]):
        return True
    if hi is not None and (value > hi[1] if hi[0] == "le" else value >= hi[1]):
        return True
    return False


def _numeric_field(finfo):
    """True when the field's annotation is a number (int or float, optional or not)."""
    ann = finfo.annotation
    if ann in (int, float):
        return True
    args = getattr(ann, "__args__", ()) or ()
    return any(a in (int, float) for a in args) and all(a in (int, float, type(None)) for a in args)


def _int_field(finfo):
    """True when the field takes an int and not a float."""
    ann = finfo.annotation
    args = (ann,) if ann in (int, float) else (getattr(ann, "__args__", ()) or ())
    return int in args and float not in args


def advisory_numeric_fields(cls):
    """The optional, non-result numeric fields of a model: the ones
    null_scalars_over_bound must hold to NULL-never-refuse."""
    return [name for name, f in cls.model_fields.items()
            if _numeric_field(f) and not f.is_required() and f.default is None
            and name not in SCALAR_REFUSAL_KEPT]


def rate_pairs(cls):
    """The (numerator, denominator) fields of a model: every RATE_PAIR_STEMS
    pair under every prefix the model declares it with ("", local_, opp_)."""
    return [(pre + num, pre + den) for num, den in RATE_PAIR_STEMS for pre in ("", "local_", "opp_")
            if pre + num in cls.model_fields and pre + den in cls.model_fields]


def scalar_fits(finfo, v):
    """True when `v` is a value the field stores as it is."""
    import math
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    if isinstance(v, float) and not math.isfinite(v):
        return False
    lo, hi = _numeric_bounds(finfo)
    if _int_field(finfo):
        if isinstance(v, float) and not v.is_integer():
            return False
        lo = lo or ("ge", INT_FIELD_MIN)
        hi = hi or ("le", INT_FIELD_MAX)
    return not _outside(v, lo, hi)


def _whole_number(v):
    return type(v) is int or type(v) is float and v.is_integer()


def null_scalars_over_bound(cls, data):
    """model_validator(mode="before") body, run before type coercion: the
    input with every advisory numeric field (advisory_numeric_fields) whose
    value does not fit (scalar_fits) set to None, and with it the other half
    of its rate pair (rate_pairs): never a refusal. A match_duration that is a
    whole number is left to its own validator (_length_or_not_known), which
    takes one outside its bounds as not known too, and says so in the log."""
    if not isinstance(data, dict):
        return data
    out = None
    for name in advisory_numeric_fields(cls):
        if name not in data or data[name] is None:
            continue
        v = data[name]
        if name == "match_duration" and _whole_number(v):
            continue
        if not scalar_fits(cls.model_fields[name], v):
            if out is None:
                out = dict(data)
            out[name] = None
            _schema_log.debug("[SCALAR-BOUND] %s.%s=%r does not fit; stored as not recorded",
                              cls.__name__, name, v)
    if out is None:
        return data
    refused = {name for name in out if out[name] is None and data.get(name) is not None}
    for pair in rate_pairs(cls):
        if refused.intersection(pair):
            out.update(dict.fromkeys(pair))
    return out


_BOOL_FIELD = TypeAdapter(bool)


def null_unused_leave_figure(cls, data):
    """model_validator(mode="before") body of FfaPlayerEntry: a
    game_points_at_leave that does not fit is set to None on an entry whose
    left_early reads false (by the field's own bool rule), because the
    settlement reads and stores the figure of a left_early entry only. A
    left_early entry, or one whose left_early does not read as a bool, is
    passed on unchanged and keeps the field's refusal."""
    if not isinstance(data, dict) or data.get("game_points_at_leave") is None:
        return data
    v = data["game_points_at_leave"]
    if scalar_fits(cls.model_fields["game_points_at_leave"], v):
        return data
    try:
        left = _BOOL_FIELD.validate_python(data.get("left_early", False))
    except ValidationError:
        return data
    if left:
        return data
    _schema_log.debug("[SCALAR-BOUND] %s.game_points_at_leave=%r on a player who stayed; dropped",
                        cls.__name__, v)
    return dict(data, game_points_at_leave=None)


def _game_points_int_or_none(value, field="game_points"):
    """POINTS-TOTAL-1: what a *_game_points field of a report model holds.

    null_scalars_over_bound runs before this and turns into None what is no
    number, true, false, a fraction and an integer outside 32 bits, as for
    every advisory number. An integer inside stays as sent, whatever its sign;
    main._game_points_or_none judges it. This function alone stops a whole
    number sent as a float (7.0), which lax mode would read as 7: None, with
    the log line "[GAME-POINTS] refused <field> v=not-an-int" (no player, no
    id). Neither refuses a value, so none changes whether a report is taken.
    A stored body (held report, journal) never holds such a value: it is
    dumped from the model, where it is already None."""
    if value is None or type(value) is int:
        return value
    try:
        print(f"[GAME-POINTS] refused {field} v=not-an-int")
    except Exception:
        pass
    return None


# ── Match Submission ───────────────────────────────────────────

class CardPick(BaseModel):
    """A single card picked during a match. `rolled` is FFA-only (pushed out
    by the rolling 5-card cap; rendered red in the Recent panel) — additive
    default so 1v1/2v2/1v2 payloads are untouched."""
    card_name: str = Field(..., max_length=64, examples=["Buckshot"])
    card_rarity: str | None = Field(None, max_length=16, examples=["Common"])
    pick_order: int = Field(..., ge=1, examples=[1])
    round_number: int = Field(..., ge=1, examples=[1])
    rolled: bool = False


FFA_PLAYERS_MAX = 10       # FfaMatchReport.players
FFA_ROUNDS_WON_MAX = 20    # FfaPlayerEntry.rounds_won
# The highest round an honest offer can carry: the FFA client numbers an offer
# RoundsTotalAll() + 1 (FfaMode.cs), the sum of every seat's rounds won, so
# the game's real maximum is FFA_PLAYERS_MAX * FFA_ROUNDS_WON_MAX + 1; a 1v1
# (rounds_won <= 10 a side) stays far below it. A report whose figures pass
# its own bounds is never refused for an offer's round number (SR-CEIL).
CARD_OFFER_ROUND_MAX = FFA_PLAYERS_MAX * FFA_ROUNDS_WON_MAX + 1


class CardOfferEntry(BaseModel):
    """A single card the local player was offered during a pick phase.
    round_number capped (records-v2 r2 finding 3): an unbounded value was one
    leg of a 14 MB report -> 78 MB public board response amplification. The cap
    is the game's real maximum, CARD_OFFER_ROUND_MAX (a fixed 50 refused a
    ten-seat first-to-ten FFA whose offer was numbered 51)."""
    card_name: str = Field(..., max_length=64)
    round_number: int = Field(..., ge=1, le=CARD_OFFER_ROUND_MAX)
    was_picked: bool = False


# End-of-game BUILD STATS wire format (migration 216). One fixed-shape string
# per player, numbers only — the client renders the labels from its own
# localised catalogue, so nothing user-authored ever crosses this field:
#
#   1|hp|maxhp|dmg|aspd|reload|ammo|bullets|bursts|bounces|bspd|slow|knock|
#    spread|lifesteal|blockcd|blocks|regen|movespd|jump|jumps|size
#
# 22 pipe-separated fields; field 0 is the literal format version "1"; fields
# 1..21 are each a decimal (optionally negative, <= 3 decimal places) or "-"
# for unavailable. Structural max is 274 chars — the bound below is slack, and
# the ANCHORED regex in main.py (_clean_end_stats / _END_STATS_RE) is the real
# authority: anything that does not match is stored as NULL rather than
# failing the report. ADVISORY — outside every frozen HMAC canonical
# (1v1 7-field, 1v2 10-field, 2v2 11-field, FFA "ffa:"-tagged); none of those
# strings change for this field (hard rule #5).
END_STATS_MAX_LEN = 300


# The longest game length a report can state, in seconds (one day).
MATCH_LENGTH_MAX = 86400


def _length_or_not_known(mode: str):
    """The match_duration validator of the four report models. The client measures the length
    with the PC's clock, which can be set during a game: a whole number (86401.0 too) below 0 or
    above MATCH_LENGTH_MAX becomes None ("not known") before the field's own bound is asked, so the
    report is not refused for it. What is no whole number (a text, a fraction, true) is None before
    this runs (null_scalars_over_bound). A length that is wrong but inside the bounds is not seen
    here."""
    def known(cls, v, read, info):
        if not _whole_number(v) or 0 <= v <= MATCH_LENGTH_MAX:
            v = read(v)
            if v is None or v <= MATCH_LENGTH_MAX:
                return v
        sent = int(v) if abs(v) < 10 ** 10 else "a longer number"   # no clock's length; may be an account's id
        print(f"[REPORT-LENGTH] {mode} room={info.data.get('photon_room_id')!r} sent={sent}: taken as not known")
        return None
    return field_validator("match_duration", mode="wrap")(known)


class KeptReport(BaseModel):
    """A part of a match report that is kept as its dump (the held reports and
    the two report journals). A copy on file is compared with the same report
    sent again, maybe by a build from before migration 441: that one counts a
    null key and a missing key as two different reports. So a field of
    KEPT_BEFORE is always in the dump, null or not, as in every copy on file,
    and any other field is in it only when the report carried a value for it.

    KEPT_BEFORE holds the names that every build puts in its dump. A field that
    comes later stays out of it: then nothing else is needed for that field."""
    KEPT_BEFORE: ClassVar[frozenset] = frozenset()

    @model_serializer(mode="wrap")
    def _later_keys_only_when_sent(self, handler):
        out = handler(self)
        for name in type(self).model_fields:
            if name not in self.KEPT_BEFORE and (out.get(name) is None or name not in self.model_fields_set):
                out.pop(name, None)
        return out


class PlayerMatchData(KeptReport):
    """Data about one player in a match report."""
    KEPT_BEFORE: ClassVar[frozenset] = frozenset((
        "steam_id display_name cards card_offers end_stats").split())
    steam_id: str = Field(..., max_length=20, examples=["76561198012345678"])
    display_name: str = Field(..., max_length=64, examples=["PlayerOne"])
    cards: list[CardPick] = Field(default_factory=list, max_length=200)
    # max_length (r2 finding 3): honest clients send <= ~30 offers (prod
    # max); 1024 is 34x headroom, and only a forged report can exceed it —
    # rejecting the whole forged report is fine, an honest one never trips.
    card_offers: list[CardOfferEntry] = Field(default_factory=list, max_length=1024)
    # r3 finding 1: the picks array was the LAST unbounded list on the
    # report — 80k entries fit under the body cap and each one persisted.
    # Honest ceiling is ~30 picks; 200 is generous headroom.
    # Optional: absent from every client that predates the feature, and those
    # reports must still record normally. NULL is "not recorded", never a build
    # of zeroes (#257). Shared by 1v1, 2v2 and 1v2 — the slot this object sits
    # in already carries the seat, so no viewer-orientation mapping is needed.
    end_stats: str | None = Field(None, max_length=END_STATS_MAX_LEN)


class MatchReport(BaseModel):
    """
    The payload the BepInEx mod sends when a match ends.
    The host player's mod submits this.
    """
    player1: PlayerMatchData
    player2: PlayerMatchData
    p1_rounds_won: int = Field(..., ge=0, le=10, examples=[3])
    p2_rounds_won: int = Field(..., ge=0, le=10, examples=[1])
    p1_points_total: int = Field(0, ge=0, examples=[15])
    p2_points_total: int = Field(0, ge=0, examples=[8])
    p1_game_points: int | None = None
    p2_game_points: int | None = None

    @field_validator("p1_game_points", "p2_game_points", mode="before")
    @classmethod
    def _game_points_ints_only(cls, value, info):
        return _game_points_int_or_none(value, info.field_name)
    photon_room_id: str | None = Field(None, max_length=64)
    game_version: str | None = Field(None, max_length=32, examples=["v1.1.2.a75ee335a"])
    region: str | None = Field(None, max_length=8, examples=["us"])
    match_duration: int | None = Field(None, ge=0, description="Duration in seconds")
    _length = _length_or_not_known("1v1")
    started_at: datetime | None = None
    hmac_signature: str | None = Field(None, max_length=128)
    is_ranked: bool = Field(False, description="Whether both players had ranked enabled")
    reported_by_steam_id: str = Field(..., max_length=20)
    # Anti-cheat advisory signals. Reporter's per-match input counts. NOT in HMAC —
    # these can be spoofed but provide a useful weak signal alongside duration + card count.
    local_shots_fired: int | None = Field(None, ge=0)
    local_blocks_raised: int | None = Field(None, ge=0)
    # Gun-accuracy + block-success counters (v1.23). Feed into reporter's lifetime totals so
    # Hit %/Block % can be shown on leaderboards. Also NOT in HMAC (advisory).
    local_bullets_fired: int | None = Field(None, ge=0)
    local_bullets_hit: int | None = Field(None, ge=0)
    local_blocks_activated: int | None = Field(None, ge=0)
    local_blocks_successful: int | None = Field(None, ge=0)
    # Per-match average FPS. local_avg_fps = reporter's, opponent_avg_fps = sniffed
    # off the opponent's Photon `cr_fps` custom property (only present when the
    # opponent also has the mod). Display-only; never feeds Glicko or anti-cheat.
    local_avg_fps: int | None = Field(None, ge=0, le=10000)
    opponent_avg_fps: int | None = Field(None, ge=0, le=10000)
    # Input-rate metrics (v1.29, Compare tab "avg keystrokes/sec"). Reporter's
    # per-match counts, gathered only during active combat (alive + in round).
    # Advisory / display-only, NOT in HMAC.
    local_keys_pressed: int | None = Field(None, ge=0)
    local_active_seconds: float | None = Field(None, ge=0, le=86400)
    # #50 macro detector: count of 1-second windows whose gameplay-key event
    # rate was superhuman on the reporter's client. Advisory, NOT in HMAC.
    local_macro_suspect_seconds: int | None = Field(None, ge=0, le=86400)
    # Per-second diagnostic evidence for that detector. Timeline entries are
    # "elapsedSecond:keyRate:clickRate" and contain suspect windows only.
    local_macro_peak_kps: int | None = Field(None, ge=0, le=32767)
    local_macro_peak_cps: int | None = Field(None, ge=0, le=32767)
    local_macro_peak_eps: int | None = Field(None, ge=0, le=32767)
    local_macro_timeline: str | None = Field(None, max_length=1024)
    # The elected reporter receives the other player's compact evidence via
    # cr_gstats so macros on either side can be diagnosed.
    opp_macro_suspect_seconds: int | None = Field(None, ge=0, le=86400)
    opp_macro_peak_kps: int | None = Field(None, ge=0, le=32767)
    opp_macro_peak_cps: int | None = Field(None, ge=0, le=32767)
    opp_macro_peak_eps: int | None = Field(None, ge=0, le=32767)
    opp_macro_timeline: str | None = Field(None, max_length=1024)
    # v1.30 item 4 — opponent's per-game combat stats (their cr_gstats Photon
    # prop snapshot) + the cumulative scoring timeline for the history hover
    # graph. All advisory; not in HMAC.
    opp_bullets_fired: int | None = Field(None, ge=0)
    opp_bullets_hit: int | None = Field(None, ge=0)
    opp_blocks_activated: int | None = Field(None, ge=0)
    opp_blocks_successful: int | None = Field(None, ge=0)
    opp_keys_pressed: int | None = Field(None, ge=0)
    opp_active_seconds: float | None = Field(None, ge=0, le=86400)
    # R-009: what the reporter's game counted about the OTHER player while it
    # ran, for an opponent whose own game sends nothing. Sent only for a counter
    # that ran; `seen_blocks_about` is true when the block count can hold blocks
    # the player did not press. Kept apart from opp_* on purpose: a non-zero
    # opp_* value is read as proof that the opponent has the mod. Shown in the
    # session report only (seen_play.py); all advisory, NOT in HMAC.
    seen_bullets_fired: int | None = Field(None, ge=0, le=1_000_000)
    seen_bullets_hit: int | None = Field(None, ge=0, le=1_000_000)
    seen_blocks_activated: int | None = Field(None, ge=0, le=1_000_000)
    seen_blocks_successful: int | None = Field(None, ge=0, le=1_000_000)
    seen_blocks_about: bool | None = None

    @field_validator("seen_bullets_fired", "seen_bullets_hit", "seen_blocks_activated",
                     "seen_blocks_successful", "seen_blocks_about", mode="before")
    @classmethod
    def _seen_or_absent(cls, v, info):
        """A bad side figure is dropped and the match report is taken: only a
        whole number from 0 to 1,000,000 is a count, and only true or false is
        an `about`. Everything else reads as absent, never as a refusal."""
        if info.field_name == "seen_blocks_about":
            return v if isinstance(v, bool) else None
        whole = isinstance(v, int) and not isinstance(v, bool)
        return v if whole and 0 <= v <= 1_000_000 else None

    # The stricter count of successful blocks (strict_blocks.py): the
    # reporter's own, and the other player's as that player's game published
    # it. Sent beside local_/opp_blocks_successful, whose meaning stays, and
    # only when /mod-version names `blocks_strict`. Advisory, NOT in HMAC.
    local_blocks_strict: int | None = Field(None, ge=0, le=1_000_000)
    opp_blocks_strict: int | None = Field(None, ge=0, le=1_000_000)
    # The presses that local_/opp_blocks_strict are counted against, each from the
    # game of the player it speaks of; opp_ is NULL unless that game published it.
    # local_/opp_blocks_activated are other counts: they have the presses between
    # the points too, and not those with the mod's page open.
    local_blocks_strict_presses: int | None = Field(None, ge=0, le=1_000_000)
    opp_blocks_strict_presses: int | None = Field(None, ge=0, le=1_000_000)

    @field_validator("local_blocks_strict", "opp_blocks_strict",
                     "local_blocks_strict_presses", "opp_blocks_strict_presses", mode="before")
    @classmethod
    def _strict_or_absent(cls, v):
        """Only a whole number from 0 to 1,000,000 is a count. Everything else
        reads as absent, never as a refusal of the report."""
        counted = isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 1_000_000
        return v if counted else None

    point_timeline: str | None = Field(None, max_length=512)
    # July 21 — FPS/lag exploit telemetry (advisory anti-cheat, NOT in HMAC).
    # local_* = reporter's own counters; opp_* = sniffed off the opponent's
    # extended cr_gstats Photon prop. Old clients omit all of these → None →
    # NULL columns → heuristics skip. Timelines are comma-separated ints
    # ("142,138,61,..."), truncated client-side; le bounds keep a crafted
    # value from overflowing the SMALLINT columns and 500'ing the submit.
    local_fps_timeline: str | None = Field(None, max_length=512)
    opp_fps_timeline: str | None = Field(None, max_length=512)
    local_freeze_count: int | None = Field(None, ge=0, le=30000)
    local_freeze_focused_count: int | None = Field(None, ge=0, le=30000)
    local_freeze_total_sec: float | None = Field(None, ge=0, le=86400)
    # SERVER-CONTRACT NOTE ONLY — no field is declared here by this client pass,
    # and nothing below changes behaviour. Since the Sept 16 client batch the
    # reporter also sends two integers on this body:
    #     local_freeze_epoch, opp_freeze_epoch
    # They are the COUNTING SEMANTIC of the three local_freeze_* / two
    # opp_freeze_* columns above, not a version: 1 = the pre-batch definition,
    # which credited one stall TWICE (Math.Max(unscaledDeltaTime, wallGap), both
    # sampled per tick) and is therefore inflated ~2x; 2 = the monotonic
    # single-trip definition; ABSENT or 0 = a client older than the tag, which is
    # UNKNOWN and must not be laundered into either era. The peer's value rides
    # cr_gstats field 24 and reaches opp_freeze_epoch the same way opp_freeze_*
    # already does. reporter_mod_version cannot substitute: a locally built DLL
    # reports the last shipped version (learning #301).
    # Pydantic v2 ignores undeclared fields, so the additions are inert on the
    # deployed server and an older server keeps working. The pin that statement
    # is checked against is PRODUCTION 0cc7f75 — the revision running on both
    # backend boxes — and not the cc92498 tail this comment used to name: that
    # tail is retired and was never deployed, so a contract validated against it
    # is validated against a model production does not run (#302 — a claim has
    # to be traceable to the thing it describes). On 0cc7f75 no model in this
    # file sets extra="forbid", and the reporting endpoints in main.py neither
    # store nor classify these two fields.
    #
    # THE CLIENT'S GUARANTEE STOPS AT THE WIRE. What the Sept 16 client batch
    # delivers is that every row a CURRENT client reports carries a counting
    # semantic on the body, and that a peer's value reaches the reporter tagged
    # or not at all. It does NOT deliver a partitioned history: nothing on
    # 0cc7f75 persists either field, so stored rows have no partition key and
    # the advisory freeze classifier and the admin evidence view still compare
    # across the two eras. That is a server pass — declare both fields, store
    # them beside the counters they describe, treat pre-batch rows as epoch 1,
    # and make both consumers refuse a comparison whose epochs differ — and it
    # is OUT OF SCOPE for the client batch that added them.
    local_ping_avg: int | None = Field(None, ge=0, le=30000)
    local_ping_max: int | None = Field(None, ge=0, le=30000)
    local_recv_gap_count: int | None = Field(None, ge=0, le=30000)
    # le bound: stored in an INTEGER column — an unbounded crafted value would
    # otherwise 500 the whole submit at the DB. 1h in ms covers any real gap.
    local_recv_gap_max_ms: int | None = Field(None, ge=0, le=3600000)
    # The reporter's observation of the OPPONENT's heartbeat gaps — stored on
    # the opponent's side of the match row.
    opp_hb_gap_count: int | None = Field(None, ge=0, le=30000)
    opp_freeze_count: int | None = Field(None, ge=0, le=30000)
    opp_freeze_focused_count: int | None = Field(None, ge=0, le=30000)
    opp_recv_gap_count: int | None = Field(None, ge=0, le=30000)
    # July 22 item 3 — latency timelines (own 3s GetPing samples; opponent's
    # via cr_gstats field 12) + reporter-computed opponent average.
    local_ping_timeline: str | None = Field(None, max_length=512)
    opp_ping_timeline: str | None = Field(None, max_length=512)
    opp_ping_avg: int | None = Field(None, ge=0, le=30000)
    # July 22 — cumulative Hit%/Block% timelines ("fired:hit,..." /
    # "dmgTaken:blocksSucc,...", 3s cadence) + per-point timestamps
    # ("12,47,89" seconds since match start, one per point_timeline entry).
    local_hit_timeline: str | None = Field(None, max_length=1024)
    opp_hit_timeline: str | None = Field(None, max_length=1024)
    local_block_timeline: str | None = Field(None, max_length=1024)
    opp_block_timeline: str | None = Field(None, max_length=1024)
    point_times: str | None = Field(None, max_length=512)
    # Aug 6 items 1+4 — expanded combat telemetry. All advisory, outside the
    # frozen 7-field HMAC. Damage timelines are cumulative ints (local = 5s
    # buckets, opp = ~3s cr_gstats samples). Deaths are the reporter's LOCAL
    # observations of both seats (every client simulates every death).
    # -1 is the client's "never observed" sentinel for the OPPONENT fields:
    # an older (18-field cr_gstats) peer sends no expanded telemetry, and
    # persisting its reset ZEROES alongside a real match duration would
    # permanently depress that player's DPS average with data nobody measured
    # (#257 — NULL and 0 are different facts). ge=-1 lets the sentinel through
    # validation; submit_match maps any negative to NULL before storing.
    # SR-CEIL: the damage totals take the whole C# int range the mod can send
    # ((int) of its float total), the same range as one damage sample; any
    # negative is stored as NULL by submit_match (_obs), never refused.
    local_damage_dealt: int | None = Field(None, ge=SAMPLE_VALUE_MIN, le=SAMPLE_VALUE_MAX)
    opp_damage_dealt: int | None = Field(None, ge=SAMPLE_VALUE_MIN, le=SAMPLE_VALUE_MAX)
    local_max_single_hit: int | None = Field(None, ge=-1, le=10_000_000)
    opp_max_single_hit: int | None = Field(None, ge=-1, le=10_000_000)
    local_max_health: int | None = Field(None, ge=-1, le=100_000_000)
    opp_max_health: int | None = Field(None, ge=-1, le=100_000_000)
    local_best_bounce_kill: int | None = Field(None, ge=-1, le=100_000)
    opp_best_bounce_kill: int | None = Field(None, ge=-1, le=100_000)
    local_damage_timeline: str | None = Field(None, max_length=1024)
    opp_damage_timeline: str | None = Field(None, max_length=1024)
    # SR-CEIL: the rule for a sample (sample_stream_over_ceiling above).
    check_sample_ceiling = field_validator(*MATCH_SAMPLE_FIELDS, mode="before")(_sample_stream_ceiling)
    null_over_bound = model_validator(mode="before")(null_scalars_over_bound)   # SR-CEIL: scalars
    local_deaths: int | None = Field(None, ge=0, le=1000)
    local_deaths_boundary: int | None = Field(None, ge=0, le=1000)
    local_deaths_own_bullet: int | None = Field(None, ge=0, le=1000)
    opp_deaths: int | None = Field(None, ge=0, le=1000)
    opp_deaths_boundary: int | None = Field(None, ge=0, le=1000)
    opp_deaths_own_bullet: int | None = Field(None, ge=0, le=1000)

    # Reporter-seat network observations (Release A W1). These are advisory,
    # outside every frozen HMAC canonical, and absent on older clients. The
    # submit path stores them only on the authenticated reporter's p1/p2 seat.
    local_net_writes: int | None = Field(None, ge=0, le=1_000_000)
    local_net_unchanged: int | None = Field(None, ge=0, le=1_000_000)
    local_net_move_raise_attempted: int | None = Field(None, ge=0, le=1_000_000)
    local_net_move_raise_accepted: int | None = Field(None, ge=0, le=1_000_000)
    local_net_resent_reliable: int | None = Field(None, ge=0, le=1_000_000)
    local_net_discarded: int | None = Field(None, ge=0, le=1_000_000)
    local_net_crc_loss: int | None = Field(None, ge=0, le=1_000_000)
    local_net_queued_out_max: int | None = Field(None, ge=0, le=1_000_000)
    local_net_queued_in_max: int | None = Field(None, ge=0, le=1_000_000)
    local_net_fragment_cmds: int | None = Field(None, ge=0, le=1_000_000)
    local_net_view_update_faults: int | None = Field(None, ge=0, le=1_000_000)
    local_net_hitch50: int | None = Field(None, ge=0, le=1_000_000)
    local_net_hitch200: int | None = Field(None, ge=0, le=1_000_000)
    local_net_worst_frame_ms: int | None = Field(None, ge=0, le=3_600_000)
    local_obs_gap300: int | None = Field(None, ge=0, le=1_000_000)
    local_obs_gap750: int | None = Field(None, ge=0, le=1_000_000)
    local_obs_gap1500: int | None = Field(None, ge=0, le=1_000_000)
    local_obs_max_gap_ms: int | None = Field(None, ge=0, le=3_600_000)
    local_obs_excess150: int | None = Field(None, ge=0, le=1_000_000)
    local_obs_max_excess_ms: int | None = Field(None, ge=0, le=3_600_000)
    local_obs_payload_equal_gaps: int | None = Field(None, ge=0, le=1_000_000)
    local_obs_receiver_frame_gaps: int | None = Field(None, ge=0, le=1_000_000)
    local_obs_phoenix_intervals: int | None = Field(None, ge=0, le=1_000_000)
    local_obs_batches: int | None = Field(None, ge=0, le=1_000_000)
    local_net_worst_frame_tags: str | None = Field(None, max_length=48)
    # Sept 6 batch (Group 4 item c): reporter-minted opaque session id — a
    # UUID v4 the reporting seat generated when it joined the room, repeated on
    # every game of that sitting so the server can group them into one report.
    # OPTIONAL and ADVISORY: outside the frozen 7-field HMAC canonical, never
    # derived from the room name, and a value that is not a UUID is a 422 like
    # any other schema error. Stored as matches.session_uuid (migration 298).
    session_uuid: UUID | None = None


# ── Responses ──────────────────────────────────────────────────

class MatchResponse(BaseModel):
    """Response after successfully submitting a match."""
    match_id: UUID
    winner_steam_id: str | None
    p1_new_rating: float | None = None
    p2_new_rating: float | None = None
    message: str = "Match recorded"
    xp_gained: int = 0
    xp_bonuses: list[str] = Field(default_factory=list)
    total_xp: int = 0
    level: int = 0
    series_status: str = "none"  # "none", "active", "completed"
    series_score: str = ""       # e.g. "1-0", "2-1"
    gold_gained: int = 0
    gold_bonuses: list[str] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class PlayerStatsResponse(BaseModel):
    """Full stats for a single player."""
    steam_id: str
    display_name: str
    rating: float
    rating_deviation: float
    volatility: float
    peak_rating: float = 1500.0
    total_matches: int
    wins: int
    losses: int
    win_rate: float
    ranked_enabled: bool
    discord_id: str | None = None
    discord_username: str | None = None
    # July 22 (migration 144): display name + the opt-in that gates showing it
    # to other players on the leaderboard detail panel.
    discord_display_name: str | None = None
    show_discord: bool = False
    # Spectator opt-out (migration 194) — Settings-tab toggle state.
    allow_spectators: bool = True
    gold_earned: int = 0
    gold_spent: int = 0
    # Lifetime gun accuracy + block success counters (v1.23).
    bullets_fired: int = 0
    bullets_hit: int = 0
    blocks_activated: int = 0
    blocks_successful: int = 0
    active_title: str | None = None
    active_title_color: str | None = None
    # Raw sku of the equipped title (the display name above is REWRITTEN for the
    # dynamic 'Current Rank' title, so name equality can't identify equip state).
    active_title_sku: str | None = None
    active_trail_sku: str | None = None
    active_trail_color: str | None = None
    active_trail_price: int = 0
    active_color_sku: str | None = None
    # Player body color (kind=player_color) — overrides default team color.
    active_player_color_sku: str | None = None
    active_player_color_hex: str | None = None
    active_player_color_name: str | None = None
    # Cursor color (kind=cursor_color) — recolors the in-menu mouse cursor.
    active_cursor_color_sku: str | None = None
    active_cursor_color_hex: str | None = None
    # Player effect (kind=player_effect) — in-match particle aura, synced via Photon.
    active_player_effect_sku: str | None = None
    # Hide-gold utility: true when this player has the toggle on (gold masked on
    # the leaderboard). The client uses this to render the Other-tab toggle state.
    hide_gold: bool = False
    # Appear-offline toggle: true when this player is hidden from the Home tab's
    # online/recently-online lists. Renders the Settings-tab toggle state.
    appear_offline: bool = False
    # Room rules (migration 306): the Same Cards preference for queue-matched
    # rooms — a flat bool the client's stats parse reads for free.
    pref_same_cards: bool = False
    # Multi-equip map colors (v1.23+). The client cycles through this ordered list with
    # Left Shift in-game. Empty list → no equipped map colors → ArtHandler.NextArt falls
    # through to ROUNDS' vanilla random rotation. active_color_sku above is kept for
    # backward compat — reflects the first entry of this list when present.
    active_color_skus: list[str] = Field(default_factory=list)
    # Stackable nametag rich-text styles by sku, e.g. ["nametag_bold","nametag_italic"].
    active_nametag_skus: list[str] = Field(default_factory=list)
    last_match: datetime | None
    recent_rating_history: list[dict] = Field(default_factory=list)
    # Aug 7 — the same series for FFA (ffa_match_players.rating_after joined to
    # ffa_matches.created_at, ranked games only, ghost rows excluded, oldest ->
    # newest, same cap as the 1v1 list). The two lists do NOT share a key set:
    # a 1v1 entry is {rating, rd, date}, an FFA entry is {rating, recorded_at,
    # date} — no rd (FFA has no rating_history row to take one from), and the
    # timestamp is emitted under BOTH spellings on purpose, because the frozen
    # contract names it 'recorded_at' while the 1v1 client parser this one was
    # copied from reads 'date'. That duplication is what actually lets the
    # Compare graph read both series through one code path.
    ffa_rating_history: list[dict] = Field(default_factory=list)
    top_cards: list[dict] = Field(default_factory=list)
    level: int = 0
    total_xp: int = 0
    xp_into_level: int = 0
    xp_for_next_level: int = 0
    best_ranked_streak: int = 0
    best_casual_streak: int = 0
    # Bug report 463: the current casual streak from the same full-history
    # walk as best_casual_streak, SIGNED like current_ranked_game_streak
    # (negative = loss streak).
    current_casual_streak: int = 0
    # July 20 item 5: labeled game/series ranked streaks. best_ranked_streak
    # keeps its historical per-SERIES value (old clients + Compare graph bind
    # to it); current_* are SIGNED (negative = loss streak).
    best_ranked_game_streak: int = 0
    current_ranked_game_streak: int = 0
    best_ranked_series_streak: int = 0
    current_ranked_series_streak: int = 0
    ranked_series_wins: int = 0
    ranked_series_losses: int = 0
    casual_wins: int = 0
    casual_losses: int = 0
    sweeps_given: int = 0
    sweeps_taken: int = 0
    ranked_dc_count: int = 0
    recent_form: list[dict] = Field(default_factory=list)
    # Compare-tab metrics (v1.28).
    avg_fps: int = 0
    avg_cards_per_game: float = 0.0
    worst_cards: list[dict] = Field(default_factory=list)
    achievements_unlocked: int = 0
    region_breakdown: list[dict] = Field(default_factory=list)  # [{region, matches}]
    # Compare-tab metrics (v1.29): input rate, game length, betting record,
    # and the player's rank tier (also drives the "Current Rank" title).
    avg_keys_per_sec: float = 0.0
    avg_keys_per_game: int = 0
    avg_game_seconds: int = 0
    bets_won: int = 0
    bets_lost: int = 0
    bet_gold_net: int = 0
    rank_name: str = ""
    rank_color: str = ""
    # 2v2 headline stats inline (saves the Compare tab a second endpoint).
    team_rating: float = 0.0
    team_completed_series: int = 0
    # 1v2 + FFA headline stats inline (bug #130: My Stats -> Record covered only
    # 1v1/2v2). All FLAT SCALARS on purpose — the mod parses this payload with
    # JsonUtility, which silently fails on nested arrays but picks up scalar
    # additions with zero parser changes (learnings #25 / #73).
    # 1v2 is per GAME and split by seat, matching what the 1v2 tab shows.
    ovt_solo_wins: int = 0
    ovt_solo_losses: int = 0
    ovt_duo_wins: int = 0
    ovt_duo_losses: int = 0
    # FFA: win rate is derivable from wins/games; the rest are the three
    # averages Sid asked for. avg_damage stays 0 until enough games carry the
    # new damage_dealt telemetry.
    ffa_games: int = 0
    ffa_wins: int = 0
    ffa_top3: int = 0
    ffa_avg_placement: float = 0.0
    ffa_avg_kills: float = 0.0
    ffa_avg_damage: float = 0.0
    # How many of this player's FFA games actually carry damage telemetry.
    # 0 = "no data yet", which is how the client tells that apart from a
    # legitimate ffa_avg_damage of 0.0 (a real game where they dealt none).
    ffa_damage_games: int = 0
    # Most recently observed mod version for this player (X-Mod-Version
    # header on their last mod-only request). null for non-mod players.
    mod_version: str | None = None
    # LFP Discord-ping cooldown (July 21): seconds until this player may fire
    # the next /lfp-ping. 0 = available now. Flat int — the mod's
    # JsonUtility parse picks it up with zero parser changes (learning #73).
    lfp_seconds_left: int = 0
    # Server-computed head-to-head against the optional ?viewer_steam_id
    # query param. All zero when viewer is unset or matches steam_id.
    h2h_ranked_wins: int = 0
    h2h_ranked_losses: int = 0
    h2h_casual_wins: int = 0
    h2h_casual_losses: int = 0
    h2h_series_wins: int = 0
    h2h_series_losses: int = 0
    # Aug 6 item 1 — Compare-tab scalar additions (migration 191). All FLAT
    # scalars so the client's JsonUtility parse picks them up with zero parser
    # changes (learnings #25 / #73). Defaults are the zero-data shape — a fresh
    # account (or the deploy-order window before migration 191) renders these
    # as "no data", never 500s.
    # ── "Rage Quit %" — RE-ORIENTED Aug 12 (item 12) ──────────────────────
    # It now measures HOW OFTEN THIS PLAYER'S QUICKPLAY OPPONENTS QUIT ON
    # THEM, which is what it was always meant to be. It used to measure how
    # often the player abandoned their OWN casual games — a shame stat about
    # the leaver, which is not what the name promises and not what anyone
    # wanted to read on their own profile. The NAME is unchanged (owner
    # decision); the number and every description are not.
    #
    #   numerator   = casual_dc_events where THIS player is the REPORTER
    #                 (i.e. they were the one left behind)
    #   denominator = their recorded casual 1v1 matches
    #                 + their reporter-side DC events whose own game produced
    #                   no match row
    #
    # The denominator is a UNION, not a sum: a leave at 4-0 is BOTH a recorded
    # casual match AND a DC event, and counting it twice halves the rate.
    # The two tables identify a room DIFFERENTLY (raw Photon name vs the
    # suffixed report id), so the union is computed by prefix + report ordering
    # in get_player_stats — that note is the authority, not this summary.
    #
    # This works against completely unmodded opponents — the casual DC branch
    # has no has-mod gate and resolves the leaver from ROUNDS' own vanilla
    # `u_id` player property, so a vanilla quickplay peer is fully attributable.
    casual_rage_quit_pct: float = 0.0
    # The percentage's OWN numerator: opponents who quit on this player.
    # Paired with casual_rage_quit_pct on every surface, so it must move with
    # it — a client rendering "3% (n/N)" needs n to be this number.
    casual_dc_count: int = 0
    # Same value under an unambiguous name. New clients should bind here;
    # casual_dc_count is kept in step for clients that predate the re-orientation.
    casual_opponent_dc_count: int = 0
    # The OLD number, preserved and renamed: casual games THIS player
    # abandoned (players.casual_dc_count). Neither the column nor its data was
    # touched — only what the headline percentage is computed from.
    casual_own_dc_count: int = 0
    casual_matches: int = 0
    # Damage-per-second over matches that CARRY damage telemetry (#257 —
    # pre-telemetry rows are excluded from both numerator and denominator).
    ranked_dps: float = 0.0
    ffa_dps: float = 0.0
    # Death breakdown, both-seat side-mapped sums over non-invalidated 1v1s.
    # self_death_pct = (boundary + own_bullet) / total deaths recorded.
    self_death_pct: float = 0.0
    deaths_total: int = 0
    deaths_boundary: int = 0
    deaths_own_bullet: int = 0
    # Career records (players.record_*). None = never recorded, not zero.
    record_max_single_hit: int | None = None
    record_max_health: int | None = None
    record_bounce_kill: int | None = None
    # Opponent variety over COMPLETED (non-invalidated) ranked series:
    # distinct opponents / total series.
    ranked_unique_opponents: int = 0
    ranked_total_series: int = 0
    ranked_uniqueness_pct: float = 0.0
    # ── Aug 12 item 2 — multi-mode ratings + numeric standings ────────────
    # All FLAT scalars, so the mod's JsonUtility parse picks them up with zero
    # parser changes (#25 / #73).
    #
    # Every standing is COMPETITION-STYLE (1 + how many eligible players are
    # strictly ahead) computed with the SAME eligibility filter and ordering
    # its board actually uses AS CALLED (#153) — not the endpoint's parameter
    # defaults — so the number agrees with the row the player sees. Two players
    # on identical values share a standing; the board's own ROW_NUMBER breaks
    # such a tie arbitrarily, so the shared number is the honest one.
    #
    # standing = 0 means NOT ON THAT BOARD (no games, below the entry floor, or
    # a deleted row) — it is never a real position. *_standing_population is
    # that board's total eligible population, i.e. the "of N" half of "#7 of N".
    standing: int = 0
    standing_population: int = 0
    # 2v2. team_rating / team_completed_series already existed above.
    team_rating_deviation: float = 0.0
    team_peak_rating: float = 0.0
    team_standing: int = 0
    team_standing_population: int = 0
    # FFA. peak_rating IS maintained server-side (GREATEST on every rated
    # game) but was returned by no endpoint until now.
    ffa_rating: float = 0.0
    ffa_rating_deviation: float = 0.0
    ffa_peak_rating: float = 0.0
    ffa_standing: int = 0
    ffa_standing_population: int = 0
    # 1v2 has NO RATING — glicko_ratings_1v2's rating columns are never
    # written by anything, so there is no rating, RD or peak to return and one
    # must not be invented. The 1v2 record is W/L only (ovt_solo_wins /
    # ovt_solo_losses / ovt_duo_wins / ovt_duo_losses above); the standing
    # below is that board's own ordering — games played, then win rate — over
    # the COMBINED role, which is the role the board opens on.
    ovt_standing: int = 0
    ovt_standing_population: int = 0

    model_config = {"from_attributes": True}


# ── Mini-profile card (Sept 6 Group 4 item a) — the two ADDITIVE members on
# H2HSummaryResponse (design v2 A-4). Every flat field on that model stays
# exactly as it is; an old client never reads these. Nested member names are
# chosen so that none equals a flat key the in-room line reads with a
# whole-response key search (opponent_display_name, games_total, games_won,
# games_lost, series_total, played_today, last_played_at,
# last_played_days_ago) — test_h2h_profile_card.py pins the disjointness.
class H2HProfileBlock(BaseModel):
    """The card's header: ONE player, read fresh on every request (A-2).

    Field matrix (A-5): display_name, title (+colour), tier (+colour), the
    1v1 rating and RD, and level are ALWAYS present — each is already public
    on the boards. is_online and last_seen_s are NULL when the player has
    appear_offline set. Gold and Discord identity are not carried at all.
    is_banned is true while the player is under an active ban (the one
    definition, models.player_ban_active_sql); it is the block's last key,
    so the 1.41.0 card (which reads this block by key name) is unaffected."""
    display_name: str | None = None
    title: str | None = None
    title_color: str | None = None
    tier: str = ""
    tier_color: str = ""
    rating_1v1: int = 1500
    rd_1v1: int = 350
    level: int = 0
    is_online: bool | None = None
    last_seen_s: int | None = None
    is_banned: bool = False


class H2HWinLoss(BaseModel):
    w: int = 0
    l: int = 0


class H2HRanked1v1(BaseModel):
    """_viewer_h2h_counts's answer: decided series only, a tie for neither."""
    series_w: int = 0
    series_l: int = 0
    games_w: int = 0
    games_l: int = 0


class H2HFfa(BaseModel):
    """Games both played, by who placed higher; a shared (dense-tied)
    placement counts for neither."""
    above: int = 0
    below: int = 0


class H2HOvt(BaseModel):
    """Split by the VIEWER's role: as_solo — the target was in the duo;
    as_duo — the target was the solo."""
    as_solo: H2HWinLoss = Field(default_factory=H2HWinLoss)
    as_duo: H2HWinLoss = Field(default_factory=H2HWinLoss)


class H2HLastMeeting(BaseModel):
    at: datetime
    mode: str      # ranked_1v1 | casual_1v1 | team_2v2 | ffa | ovt
    result: str    # W | L | T, oriented to the viewer


class H2HStreak(BaseModel):
    n: int
    holder: str    # viewer | target


class H2HModesBlock(BaseModel):
    """Every mode's head-to-head, oriented to the VIEWER — the viewer's own
    history, never hidden. Immutable, so the server caches it 60 s per
    (viewer, target) pair (A-2)."""
    ranked_1v1: H2HRanked1v1 = Field(default_factory=H2HRanked1v1)
    casual_1v1: H2HWinLoss = Field(default_factory=H2HWinLoss)
    team_2v2: H2HWinLoss = Field(default_factory=H2HWinLoss)
    ffa: H2HFfa = Field(default_factory=H2HFfa)
    ovt: H2HOvt = Field(default_factory=H2HOvt)
    last_meeting: H2HLastMeeting | None = None
    streak: H2HStreak | None = None
    net_rating_1v1: int = 0


class H2HSummaryResponse(BaseModel):
    """GET /api/v1/h2h/{steam_id}/{opponent_steam_id} — aggregates only, for
    the client's in-room "vs NAME · last played · H2H · ranked series" line.

    Counters, one display name and one timestamp. Nothing room-derived: no
    room name, match id or series id (a stored room name can be turned into
    a JoinRoom argument, so it is a credential, not an identifier — #463).
    Counts follow _viewer_h2h_counts's rules (both ranked and casual games;
    a series counts only when completed, not invalidated and decided; a
    completed tie is counted in series_tied and series_total, for neither
    side). last_played_at is the latest counted game that ended strictly
    before the caller's current UTC day; played_today says whether any
    counted game ended on or after that boundary; last_played_days_ago is
    the whole-UTC-day distance from last_played_at's date to that boundary's
    date, computed on the server's clock (null with last_played_at) so the
    client renders "yesterday / N days ago" without a clock of its own. All
    null/zero when the pair has no history or the opponent is unknown (name
    null too).
    """
    opponent_display_name: str | None = None
    games_total: int = 0
    games_won: int = 0
    games_lost: int = 0
    series_total: int = 0
    series_won: int = 0
    series_lost: int = 0
    series_tied: int = 0
    last_played_at: datetime | None = None
    last_played_days_ago: int | None = None
    played_today: bool = False
    # Sept 6 Group 4 item a — ADDITIVE (design v2 A-4): the mini-profile
    # card's two optional members, declared LAST so the flat fields keep
    # their place at the head of the JSON. Both null for an unknown
    # opponent; both null when a card statement failed (the flat line
    # survives — main._h2h_card_blocks).
    profile: H2HProfileBlock | None = None
    modes: H2HModesBlock | None = None


class LeaderboardEntry(BaseModel):
    """One row on the leaderboard."""
    rank: int
    steam_id: str
    display_name: str
    # Bug 342: seen within 3 minutes and not "appear offline" -- decided in
    # SQL from players.last_seen so the edge-routed standby answers it too
    # (the in-process presence map does not replicate).
    is_online: bool = False
    # Item d (Sept 6): not seen for LEADERBOARD_ACTIVE_DAYS days, decided in
    # SQL from players.last_seen (any API contact; is_online reads the heartbeat-only presence_seen_at). Such rows are only
    # returned when the board is fetched with include_inactive=true.
    inactive: bool = False
    rating: int
    rd: int
    total_matches: int
    wins: int
    losses: int
    win_rate: float
    level: int = 0
    gold: int = 0
    title: str | None = None
    title_color: str | None = None
    # Rank tier (v1.29) — mirrors the Discord rank roles (name without the
    # rating range) + the role's color as synced from Discord.
    rank_name: str = ""
    rank_color: str = ""

    model_config = {"from_attributes": True}


class LeaderboardResponse(BaseModel):
    """Full leaderboard response."""
    entries: list[LeaderboardEntry]
    total_players: int
    last_updated: datetime


class CardStatEntry(BaseModel):
    """Stats for a single card."""
    card_name: str
    card_rarity: str | None
    times_picked: int
    matches_appeared: int
    unique_players: int
    wins_with_card: int
    win_rate: float
    times_offered: int = 0
    pass_rate: float = 0.0  # Fraction of offerings rejected (0..1). Only meaningful when times_offered > 0.
    # Aug 31 (Compare > Cards metrics): 5-0 match wins carrying the card, and
    # builds that stacked >= 2 copies of it. Defaults keep a stale replica's
    # rows parseable (#422 — new response fields, absent until it rebuilds).
    sweeps_with_card: int = 0
    stacked_builds: int = 0

    model_config = {"from_attributes": True}


class MatchHistoryEntry(BaseModel):
    """One match in a player's history."""
    # Room rules (migration 306): the series' frozen {ff, sc}; None when the
    # series predates the record (the client renders nothing for None).
    rules: dict | None = None
    match_id: UUID
    opponent_steam_id: str
    opponent_name: str
    opponent_title: str | None = None
    opponent_title_color: str | None = None
    player_rounds_won: int
    opponent_rounds_won: int
    player_points: int = 0
    opponent_points: int = 0
    won: bool
    is_ranked: bool = False
    ended_at: datetime
    cards_picked: list[CardPick] = Field(default_factory=list)
    opponent_cards_picked: list[CardPick] = Field(default_factory=list)
    series_id: str | None = None
    series_score: str | None = None
    series_rating_change: float | None = None
    xp_gained: int = 0
    gold_gained: int = 0
    series_gold_gained: int = 0
    # Per-match avg FPS. None when the reporting client predates v1.25 or the opponent
    # didn't have the mod. Display-only.
    player_fps_avg: int | None = None
    opponent_fps_avg: int | None = None
    # v1.30 item 4 — per-game combat stats, viewer-relative (server maps the
    # p1/p2 columns by who's asking). None on rows predating migration 111.
    player_bullets_fired: int | None = None
    player_bullets_hit: int | None = None
    player_blocks_activated: int | None = None
    player_blocks_successful: int | None = None
    player_keys_pressed: int | None = None
    player_active_seconds: float | None = None
    opp_bullets_fired: int | None = None
    opp_bullets_hit: int | None = None
    opp_blocks_activated: int | None = None
    opp_blocks_successful: int | None = None
    opp_keys_pressed: int | None = None
    opp_active_seconds: float | None = None
    # Cumulative scoring timeline "myTotal:oppTotal,..." — already flipped to
    # the viewer's perspective server-side.
    point_timeline: str | None = None
    # July 21 — per-match FPS timelines (comma-separated ints, viewer-relative
    # like the other per-side columns). None on rows predating migration 136
    # or when the side's client didn't report one. Drives the history FPS
    # hover graph.
    player_fps_timeline: str | None = None
    opp_fps_timeline: str | None = None
    # July 22 item 3 — viewer-relative latency.
    player_ping_avg: int = 0
    opponent_ping_avg: int = 0
    player_ping_timeline: str | None = None
    opp_ping_timeline: str | None = None
    # July 22 — viewer-relative cumulative Hit%/Block% timelines
    # ("fired:hit,..." / "dmgTaken:blocksSucc,...") + per-point timestamps in
    # seconds since match start (no orientation — who scored is derived by
    # diffing point_timeline pairs). Drive the new history hover graphs.
    player_hit_timeline: str | None = None
    opp_hit_timeline: str | None = None
    player_block_timeline: str | None = None
    opp_block_timeline: str | None = None
    point_times: str | None = None
    # Bug batch item 4 — total game length in seconds (0 = unknown/legacy row).
    duration_seconds: int = 0
    # Aug 6 item 1 (migration 191) — viewer-relative damage + death telemetry.
    # None on every row recorded before the expanded-telemetry clients (#257:
    # "not recorded", never zero). damage_timeline is a cumulative-int CSV.
    player_damage_dealt: int | None = None
    opp_damage_dealt: int | None = None
    player_damage_timeline: str | None = None
    opp_damage_timeline: str | None = None
    # SR-CEIL: a stored stream that fails the sample rule is returned absent.
    check_stream_out = field_validator(
        "point_timeline", "point_times", "player_fps_timeline", "opp_fps_timeline", "player_ping_timeline",
        "opp_ping_timeline", "player_hit_timeline", "opp_hit_timeline", "player_block_timeline",
        "opp_block_timeline", "player_damage_timeline", "opp_damage_timeline", mode="after")(_stream_out_rule)
    player_deaths: int | None = None
    player_deaths_boundary: int | None = None
    player_deaths_own_bullet: int | None = None
    opp_deaths: int | None = None
    opp_deaths_boundary: int | None = None
    opp_deaths_own_bullet: int | None = None
    # Migration 216 — each side's END-OF-GAME BUILD (the 21 hold-Tab stats),
    # viewer-relative like the columns above. Format documented at
    # PlayerMatchData.end_stats. None on every pre-216 row and on any row whose
    # reporter predates the field: the client must render "no data", never a
    # build of zeroes (#257).
    player_end_stats: str | None = None
    opp_end_stats: str | None = None
    # Sept 6 batch (Group 4 item c): the reporter-minted session id this game
    # was filed under (matches.session_uuid, migration 298) — the history box
    # groups consecutive casual games by it for the "Session" button. An
    # opaque UUID string, NOT a room identifier; None on every row without one.
    session_uuid: str | None = None
    # Sept 8 item 5: true on the newest valid game of this (sitting, opponent)
    # group in this box (ranked or casual) - the row that carries the one
    # "Session" button; it opens /report?sitting=<this match>. A sitting is the
    # viewer's finished games in any mode split at 3 h gaps (main.SITTING_GAP_HOURS,
    # the My Stats Session Info rule). Additive; absent on older servers = False.
    sitting_head: bool = False
    # VOID-COUNTERS-1 (R2): true exactly when this
    # game's matches.invalidated_at is set. The history keeps a voided game and
    # marks it; nothing else in the entry changes. Additive, written last;
    # absent on older servers = False.
    voided: bool = False

    model_config = {"from_attributes": True}


class HealthResponse(BaseModel):
    """API health check response."""
    status: str = "ok"
    version: str = "1.0.0"
    database: str = "connected"
    # Player Cards face renderer identity (design v22 §2.2): the deploy step
    # asserts it EQUAL on both boxes, or the two would render different bytes
    # under one face key. pc_raqm: complex-script shaping available.
    pc_renderer_fp: str | None = None
    pc_raqm: bool | None = None
    # pc_steam_sweep: the Steam picture sweep's word — `standby` on the
    # replica, else starting / running / paused:<reason>. Role-aware by
    # design: the two boxes are SUPPOSED to disagree on it (Steam pictures
    # v2 §9), which is why the release train asserts it per role.
    pc_steam_sweep: str | None = None
    # pc_pool_rule: the card pool's membership rule this build carries
    # (main._PC_POOL_RULE; 4 = players who have run the mod AND whose id is a
    # public individual SteamID64 AND who are under no active ban by the one
    # definition, models.player_ban_active_sql, so a ban whose end has passed
    # no longer excludes them (timed bans, migration 417). 3 was the
    # 2026-09-15 merge's intersection of two decisions with any unlifted ban
    # excluding, and 2 was the mod-runner half alone). A code constant, so
    # the release train can tell the new build from the old one on a batch that
    # adds no route, and equal on both boxes by construction.
    pc_pool_rule: int | None = None
    # pc_steam_render: BOTH roles — `ok` once this box composited a stored
    # Steam picture into a face through its own face path (v3 §9).
    pc_steam_render: str | None = None
    # pc_fold: the Player Cards fold this build carries (main.py's marker, v4.13
    # §8) -- probed by the release train on both roles and read by nothing
    # else. Absent on a build older than v4.13.
    pc_fold: str | None = None
    # pc_trading: the card-trading word (main._pc_trading_word, migration
    # 353): ready | off | schema_missing | partial | unknown | broken --
    # DERIVED from the accept's claim and move literals and the schema
    # probe, never a constant (#306). The connected arm probes; the
    # degraded arm reads only this process's cache (broken, the word of a
    # found schema, else unknown). Absent on a build before trading.
    pc_trading: str | None = None
    # pc_trade_gold_build: gold in a card trade (migration 434), the marker
    # "tg1-434" that exists only to be probed (#306). pc_trade_gold: "on" or
    # "off" and nothing else (main._pc_trade_gold_word; the degraded arm,
    # with no database, reads "off"). Both absent on a build before 434.
    pc_trade_gold_build: str | None = None
    pc_trade_gold: str | None = None
    # ffa_hold_fences: which generation of the FFA readmission-hold fences this
    # build carries (main._FFA_HOLD_FENCES; 1 = migration 325's held_until /
    # held_lobby honoured by the janitor lapse sweep, the poll's 3-hour sweep
    # and the poll's lease-expired arm). A code constant, equal on both boxes
    # by construction, and the ONLY thing that distinguishes the new build from
    # the old one on a batch that adds no route -- Phase A is enabling work, so
    # it has no runtime signal of its own to read (#441: a postcondition that
    # cannot fail is worse than none). Absent on any build before Phase A.
    ffa_hold_fences: int | None = None
    # rj_triage: which round of the quarantine triage view this build carries
    # (main._RJ_TRIAGE_MARKER; 2 = round 2: PT3's lobby-wide labels need every
    # comparison to have run, the read transaction holds automatic collection
    # off, and a read whose session the server ended answers 503). A code
    # constant, equal on both boxes by construction, probed by the release
    # train and read by nothing else (#306): round 2 adds no route, so this
    # value is what tells its build from the one before it. Absent on any
    # build before round 2.
    rj_triage: int | None = None
    # ticket_redaction: whether this build applies the credential rule
    # (main._TICKET_REDACTION_MARKER; 1 = log_redaction's Steam session ticket
    # rule at the bug-report receive path before the first write, in the bundle
    # scrub every stored-bundle door runs, and on the free-text fields every
    # bug-report read door serves). A code constant, equal on both boxes by
    # construction, probed by the release train and read by nothing else
    # (#306): the batch adds no route, so this value is what tells its build
    # from the one before it. Absent on any build before it.
    ticket_redaction: int | None = None
    # discord_collection: release-train verification plumbing, not a design
    # mechanism (main._DISCORD_COLLECTION_MARKER; 1 = this build serves the
    # Discord reveal's four internal routes). A code constant, equal on both
    # boxes by construction, probed by the release train and read by nothing
    # else (#306). Absent on any build before it.
    discord_collection: int | None = None
    # discord_fix: release-train verification plumbing for the Discord fix
    # (main._discord_fix_probe): 1 when this app routes the bot's pack opener
    # to its handler and the read a replay of a purchase key runs (the pack
    # row by player and nonce; round 2, M1) runs on this box's database, 0
    # when either fails (a missing column or table answers 0, not
    # "disconnected"). DERIVED from the route table and from _pc_open_for's
    # own statement, never a constant (#342): the connected arm probes, the
    # degraded arm answers the last probe's value (0 before any). Read by
    # nothing else (#306). Declared without a default, so building the answer
    # without it raises instead of silently leaving the key out. Absent on
    # any build before the fix, which is how the release train reads the old
    # build on both boxes.
    discord_fix: int
    # pc_card_art: whether this box's faces draw the top card's art
    # (main._pc_card_art_word; Discord card render parity). 3 = the renderer
    # is up, the private art bundle validated in full, and the boot proof drew
    # every entry into its rect; 1 = the renderer is up and the bundle is
    # absent or invalid (every top card keeps the name-only badge; never a
    # refusal); 0 = the renderer cannot serve faces, or an accepted bundle
    # failed its proof. DERIVED by drawing, never a constant (#342). Declared
    # without a default, so an answer built without it raises instead of
    # leaving the key out. Absent on any build before it.
    pc_card_art: int
    # pc_art_rect: release-train verification plumbing for bug 408 (the top
    # card's art geometry): the art rect of the layout this box's renderer
    # LOADED, "x0,y0,x1,y1" (main._pc_art_rect_word -> pc_face.card_art_rect,
    # rects.badge_art_back), DERIVED at every request, never a constant
    # (#342); null when the renderer module did not import. It tells a box on
    # this geometry from a box on another one even when both draw their own
    # bundle healthily, which pc_card_art (unchanged in meaning) cannot. Equal
    # on both roles and both arms; it needs no database. Read by nothing but
    # the train (#306). Declared without a default, so an answer built
    # without it raises instead of leaving the key out. Absent on any build
    # before it.
    pc_art_rect: str | None
    # ffa_game_number: whether this build keys an FFA game on the number the
    # lobby holds for it (main._FFA_GAME_NUMBER; 1 = the ffa_matches insert
    # names game_number, migration 327's column, AND the prior-game lookup
    # binds (lobby_id, game_number)). DERIVED from those two SQL literals when
    # main is imported, never written down, so a build that lost either one
    # reads 0 (#342). The release train's build discriminator for the rejoin
    # live-defects batch, which adds no route and no key to a GET answer both
    # builds serve; equal on both boxes by construction, and read by nothing
    # else (#306). Declared without a default, so building the answer without
    # it raises instead of silently leaving the key out. Absent on any build
    # before that batch, which is how the train reads the old build.
    ffa_game_number: int
    # ffa_exclusion_reasons: whether this build stores the grace exclusions
    # (main._FFA_EXCLUSION_REASONS; 1 = the settlement insert names migration
    # 389's exclusion_reasons column). DERIVED from the compiled literal on
    # import, never written down (#342); read only by the release train (#306).
    # Required on both health arms. Absent on any build before the grace
    # landing, which is how the train reads the old build.
    ffa_exclusion_reasons: int
    # ovt_solo_split: whether this build refuses a 1v2 report that moves another
    # player into the solo seat once the series holds a recorded game
    # (main._OVT_SOLO_SPLIT; 1 = submit_ovt_match's compiled constants carry the
    # refusal's 403 detail AND the trailing literal of its log line). DERIVED
    # from those two strings when main is imported, never written down, so a
    # build that lost or edited either one reads 0 (#342). The release train's
    # build discriminator for the bug 391 batch, which adds no route and no key
    # to a GET answer both builds serve; equal on both boxes by construction,
    # and read by nothing else (#306). Declared without a default, so building
    # the answer without it raises instead of silently leaving the key out.
    # Absent on any build before that batch, which is how the train reads the
    # old build.
    ovt_solo_split: int
    # lead_forfeit_pergame: whether this build settles a 2v2 lead-forfeit from
    # the server's own per-game record (team_series_games, migrations 348/351/352) rather
    # than the DC report's point snapshot (main._LEAD_FORFEIT_PERGAME; 1 =
    # update_team_live_points' compiled code loads _record_team_game_points AND
    # team_series_report_dc's loads _team_game_crossed_two). DERIVED from those
    # two wirings when main is imported, never written down, so a build that
    # lost either one reads 0 (#342). The release train's build discriminator
    # for the lead-forfeit hotfix, which adds no route and no key to a GET
    # answer both builds serve; equal on both boxes by construction, and read
    # by nothing else (#306). It is a statement about the code only: whether
    # migrations 348, 351 and 352 have been applied is proven by their own checks.
    # Declared without a default, so building the answer without it raises
    # instead of silently leaving the key out. Absent on any build before that
    # batch, which is how the train reads the old build.
    lead_forfeit_pergame: int
    # pc_card_themes: whether this box loaded the ROUNDS card -> ink colour map
    # that the Top card badge draws its name in (main._PC_CARD_THEMES, seeded
    # by migration 333). `ready` once the map is non-empty, `empty` when the
    # startup read found nothing.
    #
    # It is the release train's build discriminator for this batch, and it is
    # the batch's OWN positive signal rather than a version stamp: the map is
    # loaded once at startup from a table 333 creates, so `ready` says the new
    # code is running AND its migration landed. `empty` says the code is there
    # and the data is not, which must read as neither build and stop the train
    # (#441: the value a broken feature reports must not look like success).
    # Absent on any build before this batch, which is how the old build reads.
    pc_card_themes: str | None = None
    # ladder_hook: how many of the ranked game-reporting paths credit the worn
    # title ladder in this build (main._LADDER_HOOK). 3 since the title ladders
    # build (board row 29): submit_match, submit_team_match and
    # submit_ffa_match each call title_ladders.record_completed_games once per
    # game; it read 4 on the series-unit build (v1.41.0 item 12), whose fourth
    # site, _complete_team_series_with_ratings, plays no game. DERIVED from
    # those functions' compiled code when main is imported, never written
    # down, so a build that lost a site's call reads less (#342). The release
    # train's build discriminator for the
    # ladder-hook batch, which adds no route and no key to a GET answer both
    # builds serve; equal on both boxes by construction, and read by nothing
    # else (#306). Declared without a default, so building the answer without
    # it raises instead of silently leaving the key out. Absent on any build
    # before that batch, which is how the train reads the old build.
    ladder_hook: int
    # team_dc_fallback: whether the database this box is connected to has the
    # two columns migration 356 adds, which the 2v2 disconnect deferral reads
    # and writes (main._team_dc_fallback_probe). 1 when a probe naming every
    # dc_fallback_* column the deferral's SQL names runs, 0 when it fails for
    # a missing column or table. The column list is DERIVED from that SQL
    # when main is imported, never written down (#342). It asks the
    # database: the connected arm probes, the degraded arm answers the last
    # probe's value (0 before any). The release train's discriminator for
    # the migration as the api sees it, on both roles (the standby's schema
    # arrives by replication); read by nothing else (#306). Declared without a
    # default, so building the answer without it raises instead of silently
    # leaving the key out. Absent on any build before the 2v2 deferral batch,
    # which is how the train reads the old build.
    team_dc_fallback: int
    # ffa_finishing_count: whether the database this box is connected to has
    # the four columns the ranked-FFA finishing-count rule reads and writes
    # (board row 28; main._ffa_finishing_count_probe): ffa_lobbies.member_ids
    # and .departed_ids, ffa_match_players.left_early and .absent. 1 when a
    # probe naming every one of them runs, 0 when it fails for a missing
    # column or table. The column lists are DERIVED from ffa_lobby_start's,
    # ffa_queue_leave's and submit_ffa_match's compiled SQL when main is
    # imported, never written down (#342). It asks the database: the
    # connected arm probes, the degraded arm answers the last probe's value
    # (0 before any). Migration 363 adds no column of its own -- the rule is
    # new code over an unchanged schema -- so this is the release train's
    # discriminator for that code, on both roles (the standby's schema
    # arrives by replication); read by nothing else (#306). Declared without
    # a default, so building the answer without it raises instead of
    # silently leaving the key out. Absent on any build before this batch,
    # which is how the train reads the old build.
    ffa_finishing_count: int
    # read_gate: the verified-reads stage this box acts on (read_gate.py):
    # off | log | enforce, or unknown while this process has never read the
    # stage (gated reads then answer 503). The connected arm reads the stage
    # (TTL-cached); the degraded arm answers the cached value with no I/O.
    # read_gate_build: the lane's fixed build marker ("vr1"), equal on both
    # boxes by construction; read by the release train and nothing else
    # (#306). Both declared without a default, so a constructor that omits
    # either raises instead of silently leaving the key out; absent on any
    # build before verified reads.
    read_gate: str
    read_gate_build: str
    # binder_standings: item 20's fixed build marker (1): this build attaches
    # the subjects' standings to the collection read. The collection route
    # needs a signed request on every build and answers an unsigned probe
    # alike on old and new, so this word is the release train's build
    # discriminator; read by the train and nothing else (#306). Required, so
    # a constructor that omits it raises; absent on any build before item 20.
    binder_standings: int
    # pc_motion: how many of the dance-card motion routes are registered on
    # this app (main._PC_MOTION_ROUTES, design S11.3): the motion upload, the
    # per-visit motion read, the atlas, the selection and the bot's motion
    # preview GIF -- 5 on this build. DERIVED from app.routes on every
    # request, never written down, so a build that lost a route's
    # registration reads fewer (#306/#342). The build discriminator for the
    # dance-cards batch, equal on both boxes by construction and read by
    # nothing else. Declared without a default, so building the answer
    # without it raises instead of silently leaving the key out. Absent on
    # any build before that batch, which is how the old build reads.
    pc_motion: int
    # motion_size_build: release-train verification plumbing, not a design
    # mechanism (1 = the atlas route answers the larger size names too). Build
    # identity only: the literal 1 in each of main.health_check's two
    # HealthResponse constructors (the answer with the database and the
    # degraded answer), equal on both roles by construction. Probed by the
    # release train, read by nothing else (#306). No default; absent before it.
    motion_size_build: int
    # title_ladders: how many ladders the catalogue this build serves holds
    # (main._title_ladders_health_word -> title_ladders.LADDERS): 32 on the
    # five-tier build (board row 29). DERIVED on every request from the list
    # the read route and the hook read, never written down (#342). The build
    # discriminator for the title ladders batch, which adds no route; equal on
    # both boxes by construction and read by nothing else (#306). Declared
    # without a default, so building the answer without it raises instead of
    # silently leaving the key out. Absent on any build before that batch.
    title_ladders: int
    # janitor_selftest: the verdict of this api process's boot janitor SQL
    # self-test (main._janitor_selftest_marker; 1 = it ran and every statement
    # passed, 0 = it ran and did not pass, 2 = skipped on the read replica,
    # 3 = not finished yet). DERIVED from the report the self-test recorded,
    # never written down (#342), and ROLE-AWARE by design: the primary reads 1
    # once its self-test has passed and the standby reads 2, so the release
    # train asserts it per role; read by nothing else (#306). Declared without
    # a default, so building the answer without it raises instead of silently
    # leaving the key out. Absent on any build before it, which is how the
    # train reads the old build.
    janitor_selftest: int
    # janitor_selftest_build: release-train verification plumbing, not a
    # design mechanism (main._JANITOR_SELFTEST_BUILD; 1 = this build checks
    # each janitor statement by its class and reports janitor_selftest). A
    # code constant, equal on both boxes by construction, so the train can
    # read it through the edge where janitor_selftest differs by role;
    # probed by the release train and read by nothing else (#306). Declared
    # without a default, so building the answer without it raises instead
    # of silently leaving the key out. Absent on any build before it.
    janitor_selftest_build: int
    # session_report: whether GET /api/v1/report is bound on this app AND the
    # database this box is connected to has every table and column the route's
    # statements name (main._session_report_probe: 1 yes, 0 no; the degraded
    # arm answers the last probe). The statements are the report's own
    # constants, named and held complete by tests (#342). The release train's
    # build discriminator for board rows 30a/30d/30g, which add no route; read
    # by nothing else (#306).
    # Declared without a default, so building the answer without it raises
    # instead of silently leaving the key out. Absent on any build before
    # those rows, which is how the train reads the old build.
    session_report: int
    # connect_failure: how many of the connect-failure design's eight I2
    # writers (the lock, the poll, connect, assembly, the leave, the verdict,
    # the report and the release) are wired to their seat-row write in this
    # build (main._CONNECT_FAILURE; 8 = every one). DERIVED from those
    # functions' compiled code when main is imported, never written down, so
    # a build that lost a writer's wiring reads less than 8 (#342). The
    # release train's build discriminator for the connect-failure batch; read
    # by nothing else (#306). Declared without a default, so building the
    # answer without it raises instead of silently leaving the key out.
    # Absent on any build before that batch, which is how the train reads the
    # old build.
    connect_failure: int
    # ffa_readmit: how many of the FFA mid-game readmission wiring sites (the
    # flag at lock, present_at, the hold, the janitor arms, the readmission
    # route, discovery, epoch version 2, the report journal and the spectator
    # headroom) load their helper in this build (main._FFA_READMIT; 9 = every
    # one). DERIVED from compiled code, never written down (#342); the release
    # train's build discriminator for the readmission batch, read by nothing
    # else (#306). No default, so building the answer without it raises.
    ffa_readmit: int
    # match_hold: the 2v2 and 1v2 mid-game readmission server half
    # (main._MATCH_HOLD; 1 = this build). A marker read by nothing else
    # (#306); the release train's build discriminator for it. No default,
    # so building the answer without it raises.
    match_hold: int
    # tournament_fence: the tournament fence lane's server half
    # (main._TOURNAMENT_FENCE; 1 = this build: the double-elimination
    # topology fix, the serialized tournament lifecycle and the locked-leave
    # gate on unsignup). A marker read by nothing else (#306); the release
    # train's build discriminator for it, since the lane adds no route. No
    # default, so building the answer without it raises.
    tournament_fence: int
    # auto_log: the automatic post-match log upload (main._auto_log_health_word).
    # auto_logs.AUTO_LOG_REVISION when POST /api/v1/logs/auto is MOUNTED on the
    # app that answers -- read from the routing table on every request, never
    # written down (#342) -- and 0 when the module is present but its route is
    # not. 1 = the revival build (migration 373); 2 = AUTOLOG-BIN-1 (the bug
    # list without automatic logs, a 14-day prune floor), so 1 is how the
    # train reads the build before it. Code-only and role-blind, so both boxes
    # answer it alike, through the edge too; read by nothing else (#306).
    # Declared without a default, so building the answer without it raises
    # instead of silently leaving the key out. Absent before the revival.
    auto_log: int
    # seat_evidence: whether this build serves the seat-evidence lane
    # (main._seat_evidence_health_word; 1 = the four seat-evidence routes are
    # registered on the app, else 0). DERIVED on every request; equal on both
    # roles by construction; read by nothing else. Declared without a
    # default, so building the answer without it raises instead of silently
    # leaving the key out. Absent on any build before the lane.
    seat_evidence: int
    # card_evidence: whether this build serves the card draw evidence lane
    # (main._card_evidence_health_word; 1 = the three card routes are
    # registered on the app, else 0). Derived on every request; equal on both
    # roles; no default, as above. Absent on any build before the lane.
    card_evidence: int
    # card_evidence_parked: how many card games the worker's last card pass
    # left parked under its revision (card_evidence.parked: visits that
    # raised a deterministic fault up to the attempt bound, skipped until new
    # input, another revision or the re-probe interval). Read from this
    # process's memory, so it answers on both arms;
    # card_evidence.PARKED_UNKNOWN before this worker's first pass and on a
    # box that runs no worker. No default, as above.
    card_evidence_parked: int
    # card_evidence_parked_oldest_s: how long ago, in whole seconds, the
    # oldest of those games was parked (none parked: zero); the same source,
    # the same unknown value, no default.
    card_evidence_parked_oldest_s: int
    # combat_evidence: whether this build serves the combat evidence lane
    # (main._combat_evidence_health_word; 1 = both combat evidence routes are
    # registered on the app, else 0). Derived on every request; equal on both
    # roles. No default, as above. Absent on any build before the lane.
    combat_evidence: int
    # admin_evidence: whether this build serves the admin evidence report
    # (main._admin_evidence_health_word; 1 = the four report routes are
    # registered on the app, else 0). Derived on every request; equal on both
    # roles. No default, as above. Absent on any build before the lane; the
    # landing's build discriminator, since the report routes answer 403 on
    # every build (the internal prefix) and cannot be probed for presence.
    admin_evidence: int
    # admin_report_p2_build: release-train verification plumbing, not a
    # design mechanism (main._admin_report_p2_build_health_word; 1 = this
    # build's admin evidence report carries phase 2, the evidence sections,
    # else 0). Derived on every request; equal on both roles, so the train can
    # read it through the edge (learning 794): phase 2 adds no route, and the
    # report routes answer 403 on every build. No default, as above. Absent on
    # any build before phase 2.
    admin_report_p2_build: int
    # leave_anchor: release-train verification plumbing, not a design
    # mechanism (main._LEAVE_ANCHOR_BUILD; 1 = this build carries the
    # small-abc lane: dc_events.leave_anchor_at, migration 391). A code
    # constant, equal on both roles by construction, so the train can read
    # it through the edge; the lane adds no route and no other health word,
    # and it is the only key that tells a stale box from a refreshed one
    # (learnings 780, 794). Probed by the release train and read by nothing
    # else (#306). No default, as above. Absent on any build before it.
    leave_anchor: int
    # shop_floor: release-train verification plumbing, not a design
    # mechanism (main._SHOP_FLOOR_BUILD; 1 = this build carries the
    # cosmetics lane: shop_items.min_client_version, migration 397). A code
    # constant, equal on both roles by construction, so the train can read
    # it through the edge; the lane adds no route and no other health word,
    # and it is the only key that tells a stale box from a refreshed one
    # (learnings 780, 794). Probed by the release train and read by nothing
    # else (#306). No default, as above. Absent on any build before it.
    shop_floor: int
    # tzdata_declared: release-train verification plumbing, not a design
    # mechanism (main._TZDATA_DECLARED_BUILD; 1 = this build's requirements
    # declare tzdata). A code constant, equal on both roles by construction,
    # so the train can read it through the edge. The batch adds no route;
    # `build_manifest` below also changes with it (one more wheel in the
    # image, so the build context and the wheel inventory move), but that
    # value cannot be predicted (it hashes a file only the image build
    # writes). This is the key whose expected value is known before the
    # build (learnings 780, 794). Probed by the release train and read by
    # nothing else (#306). No default, as above. Absent on any build before
    # it.
    tzdata_declared: int
    # ffa_leave_figure: release-train verification plumbing, not a design
    # mechanism (main._FFA_LEAVE_FIGURE_BUILD; 1 = this build's FFA report
    # route requires game_points_at_leave on a left_early entry that is not
    # absent). A code constant, equal on both roles by construction, so the
    # train can read it through the edge; the batch adds no route, and this is
    # the key that tells a stale box from a refreshed one (learnings 780, 794).
    # Probed by the release train and read by nothing else (#306). No default,
    # as above. Absent on any build before it.
    ffa_leave_figure: int
    # region_pick_build: release-train verification plumbing, not a design
    # mechanism (main._REGION_PICK_BUILD; 1 = this build's 1v1 room picker
    # reads each seat's bound from the two seats' home references). A code
    # constant, equal on both roles by construction, so the train can read it
    # through the edge; the batch adds no route, and this is the key that
    # tells a stale box from a refreshed one (learnings 780, 794). Probed by
    # the release train and read by nothing else (#306). No default, as
    # above. Absent on any build before it.
    region_pick_build: int
    # rehearsal_four_build: release-train verification plumbing, not a design
    # mechanism (main._REHEARSAL_FOUR_BUILD; 1 = this build carries the
    # rehearsal-four batch). It names build identity only. A code constant,
    # equal on both roles by construction, so the train can read it through
    # the edge; the batch adds no route, and this is the key that tells a
    # stale box from a refreshed one (learnings 780, 794). Probed by the
    # release train and read by nothing else (#306). No default, as above.
    # Absent on any build before it.
    rehearsal_four_build: int
    # music_delist_build: release-train verification plumbing, not a design
    # mechanism (main._MUSIC_DELIST_BUILD; 1 = this build carries the
    # music-delist lane's readers and its account-deletion fix). It names
    # build identity only. A code constant, equal on both roles by
    # construction, so the train can read it through the edge; the lane adds
    # no route, and this is the key that tells a stale box from a refreshed
    # one (learnings 780, 794). Probed by the release train and read by
    # nothing else (#306). No default, as above. Absent on any build before it.
    music_delist_build: int
    # server_fix_1114_build: release-train verification plumbing, not a design
    # mechanism (main._SERVER_FIX_1114_BUILD; 1 = this build carries the
    # server-fix-1114 batch). It names build identity only. A code constant,
    # equal on both roles by construction, so the train can read it through
    # the edge; the batch adds no route, and this is the key that tells a
    # stale box from a refreshed one (learnings 780, 794). Probed by the
    # release train and read by nothing else (#306). No default, as above.
    # Absent on any build before it.
    server_fix_1114_build: int
    # ask6_invites_build: release-train verification plumbing, not a design
    # mechanism (main._ASK6_INVITES_BUILD; 1 = this build carries the lobby
    # invites batch: migrations 415 and 416 and the five invite routes). A
    # code constant, equal on both roles by construction, so the train can
    # read it through the edge (learnings 780, 794). Probed by the release
    # train and read by nothing else (#306). No default, as above. Absent on
    # any build before it.
    ask6_invites_build: int
    # casual_streak_build: release-train verification plumbing, not a design
    # mechanism (main._CASUAL_STREAK_BUILD; 1 = this build's player-stats
    # answer carries current_casual_streak). It names build identity only. A
    # code constant, equal on both roles by construction, so the train can
    # read it through the edge; the lane adds no route, and this is the key
    # that tells a stale box from a refreshed one (learnings 780, 794). Probed
    # by the release train and read by nothing else (#306). No default, as
    # above. Absent on any build before it.
    casual_streak_build: int
    # server_batch2_build: release-train verification plumbing, not a design
    # mechanism (main._SERVER_BATCH2_BUILD; 1 = this build carries server batch
    # 2). Build identity only. A code constant, equal on both roles by
    # construction; probed by the release train alone (#306). No default.
    server_batch2_build: int
    # server_batch3_build: release-train verification plumbing, not a design
    # mechanism (main._SERVER_BATCH3_BUILD; 1 = this build carries server batch
    # 3). Build identity only. A code constant, equal on both roles by
    # construction; probed by the release train alone (#306). No default.
    server_batch3_build: int
    # qclose_build: release-train verification plumbing, not a design
    # mechanism (main._QCLOSE_BUILD; 1 = this build stores a group's in-match
    # time from the presence ping and the 1v1 live-points POST, migration 437,
    # and every closer of design D1 carries the stored hold in its own
    # status statement). It names build identity only. A code constant, equal
    # on both roles by construction, so the train can read it through the
    # edge; the lane adds no route and no answer key of its own, and this is
    # the key that tells a stale box from a refreshed one (learnings 780, 794,
    # 1186). Probed by the release train and read by nothing else (#306). No
    # default, as above. Absent on any build before it.
    qclose_build: int
    # ban_expiry_build: release-train verification plumbing, not a design
    # mechanism (main._BAN_EXPIRY_BUILD; 1 = this build reads a ban's end
    # time, player_bans.expires_at of migration 417). It names build identity
    # only. A code constant, equal on both roles by construction, so the
    # train can read it through the edge; what the batch changes is seen by
    # no phase of the train, and this is the key that tells a stale box from
    # a refreshed one (learnings 780, 794). Probed by the release train and
    # read by nothing else (#306). No default, as above. Absent on any build
    # before it.
    ban_expiry_build: int
    # ban_left_clock_build: release-train verification plumbing, not a design
    # mechanism (main._BAN_LEFT_CLOCK_BUILD; 1 = this build counts a ban's
    # seconds_left from one clock reading per statement, writes a length
    # change's end as the lesser of that reading plus the length and the ban's
    # cap, and counts the session mint's expires_in from the same reading). It
    # names build identity only. A code constant, equal on both roles by
    # construction, so the train can read it through the edge; the lane adds no
    # route and no answer key of its own, and this is the key that tells a
    # stale box from a refreshed one (learnings 780, 794, 1186). Probed by the
    # release train and read by nothing else (#306). No default, as above.
    # Absent on any build before it.
    ban_left_clock_build: int
    # qdig_build: release-train verification plumbing, not a design mechanism
    # (main._QDIG_BUILD; 1 = this build classifies held game reports, files
    # the ones with the recorded game's result and gives the digest feed its
    # plain-words keys). It names build identity only, equal on both roles
    # by construction. Probed by the release train and read by nothing else
    # (#306). No default, as above. Absent on any build before it.
    qdig_build: int
    # quarantine_needs_decision: how many pending held GAMES need an admin's
    # decision, by the last census of this process's janitor pass
    # (main._qdig_needs_decision_word); -1 on a box that does not compute it
    # (the standby, and the primary before its first census). A measured
    # value, not a marker.
    quarantine_needs_decision: int
    # held_report_rewrite_owed / _oldest_s / _unable: the held-report walk of
    # item 43 (main._qscrub_health). owed: how many account deletions are
    # still owed a walk of the held reports (deleted_steam_ids rows whose
    # held_rewritten_at is NULL) by this process's last probe; oldest_s the
    # age in seconds of the oldest of them; both -1 before a probe, on the
    # standby and without the signing secret, while a failed pass keeps the
    # last probe's two values (unable then says so). unable: why the pass cannot
    # work ("no signing secret", "standby", "pass failed", "not run"), or ""
    # when it ran. Measured values, not markers.
    held_report_rewrite_owed: int
    held_report_rewrite_oldest_s: int
    held_report_rewrite_unable: str
    # ban_cap_build: release-train verification plumbing, not a design
    # mechanism (main._BAN_CAP_BUILD; 1 = this build writes an end on every
    # ban, at most models.BAN_MAX_HOURS after its start). It names build
    # identity only. A code constant, equal on both roles by construction,
    # so the train can read it through the edge; what the batch changes is
    # seen by no phase of the train, and this is the key that tells a stale
    # box from a refreshed one (learnings 780, 794, 1186). Probed by the
    # release train and read by nothing else (#306). No default, as above.
    # Absent on any build before it.
    ban_cap_build: int
    # aer_popgate_build: release-train verification plumbing, not a design
    # mechanism (main._AER_POPGATE_BUILD; 1 = this build's evidence report
    # cache has a fixed byte allowance and builds the display population
    # once after start). It names build identity only, equal on both roles
    # by construction; probed by the release train and read by nothing else
    # (#306). No default, as above. Absent on any build before it.
    aer_popgate_build: int
    # voided_streak_build: release-train verification plumbing, not a design
    # mechanism (main._VOIDED_STREAK_BUILD; 1 = in this build every streak
    # walk leaves a voided series or game out). It names build identity only,
    # equal on both roles by construction; probed by the release train and
    # read by nothing else (#306). No default, as above. Absent on any build
    # before it.
    voided_streak_build: int
    # admin_evidence_population: the outcome of this process's most recent
    # build attempt of the evidence report's display population, or of a
    # start-up build that failed before it reached an attempt
    # (admin_evidence.population_health_word): "pending" (neither yet),
    # "ready", or "unavailable:<budget|duplicate|deadline|error>". In
    # memory, so both arms answer it; a standby answers "pending" for the
    # life of its process. No default, as above. Absent on any build before
    # it.
    admin_evidence_population: str
    # mail_spam_case_lock_build: release-train verification plumbing, not a
    # design mechanism (main._MAIL_SPAM_CASE_LOCK_BUILD; 2 = in this build
    # delete_player_data writes moderation_cases only in its last statement,
    # which skips a row another transaction holds, and the janitor finishes a
    # skipped row; a mail send keeps its order; the retention sweep waits for
    # no row lock; MDPL, the deletion's lock order against other writers and
    # its bounded new attempts, is not in it). It names build
    # identity only. A code
    # constant, equal on both roles by construction, so the train can read it
    # through the edge; the lane adds no route and no key to any answer, and
    # this is the key that tells a stale box from a refreshed one (learnings
    # 780, 794). Probed by the release train and read by nothing else (#306).
    # No default, as above. Absent on any build before it.
    mail_spam_case_lock_build: int
    # modlog_build: release-train verification plumbing, not a design
    # mechanism (main._MODLOG_BUILD; 1 = this build writes the moderator
    # log's records with the columns of migration 420 and serves its read).
    # It names build identity only. A code constant, equal on both roles by
    # construction, so the train can read it through the edge; this is the
    # key that tells a stale box from a refreshed one (learnings 780, 794,
    # 1186). Probed by the release train and read by nothing else (#306). No
    # default, as above. Absent on any build before it.
    modlog_build: int
    # admin_overview_build: release-train verification plumbing, not a design
    # mechanism (main._ADMIN_OVERVIEW_BUILD; 1 = this build serves the admin
    # pages' three reads and writes activity_hourly, migration 432). It names
    # build identity only. A code constant, equal on both roles by
    # construction. Read by the train and by the client's admin pages. No
    # default, as above. Absent on any build before it.
    admin_overview_build: int
    # roster_owner_build: release-train verification plumbing, not a design
    # mechanism (main._ROSTER_OWNER_BUILD; 1 = in this build the owner alone
    # changes the admin list through POST /api/v1/admin/admins/add and
    # /remove, and the roster read answers viewer_is_owner). It names build
    # identity only. A code constant, equal on both roles by construction, so
    # the train can read it through the edge; this is the key that tells a
    # stale box from a refreshed one (learnings 780, 794, 1186). Probed by the
    # release train and read by nothing else (#306). No default, as above.
    # Absent on any build before it.
    roster_owner_build: int
    # leave_free_build: release-train verification plumbing, not a design
    # mechanism (main._LEAVE_FREE_BUILD; 1 = this build serves the two
    # room-exit routes and the leave record, migration 438; 2 = also, a leave
    # frees its own mode's place alone). A code constant that names the build,
    # equal on both roles, read by the train. No default; absent before it.
    leave_free_build: int
    # qapply_build: release-train verification plumbing, not a design
    # mechanism (main._QAPPLY_BUILD; 1 = Accept applies a held FFA report and
    # Credit pays XP and gold without ratings; 2 = HELD-REPORTS-2: also, the
    # held-report list and digest feed carry the server's recommendation). It
    # names build identity only, equal on both roles by construction. Probed
    # by the release train, read by nothing else (#306). No default, as above.
    qapply_build: int
    # ban_sweep_build: release-train verification plumbing, not a design
    # mechanism (main._BAN_SWEEP_BUILD; 1 = this build refuses an actively
    # banned account on every state-changing route and voids its open series
    # and lobbies when the ban is written). It names build identity only. A
    # code constant, equal on both roles by construction, so the train can
    # read it through the edge; this is the key that tells a stale box from a
    # refreshed one (learnings 780, 794). Probed by the release train and read
    # by nothing else (#306). No default, as above. Absent on any build before
    # it.
    ban_sweep_build: int
    # ban_answers_build: release-train verification plumbing, not a design
    # mechanism (main._BAN_ANSWERS_BUILD; 1 = in this build GET /mod/check
    # reads the ban of an id that has no players row too, and the account
    # deletion refuses an account under an active ban). It names build
    # identity only. A code constant, equal on both roles by construction, so
    # the train can read it through the edge; this is the key that tells a
    # stale box from a refreshed one (learnings 780, 794, 1186). Probed by the
    # release train and read by nothing else (#306). No default, as above.
    # Absent on any build before it.
    ban_answers_build: int
    # ban_record_build: release-train verification plumbing, not a design
    # mechanism (main._BAN_RECORD_BUILD; 1 = in this build a ban keeps the
    # account's name and the moderators' details, the admin list answers them,
    # POST /api/v1/admin/ban/details writes them and the account deletion
    # clears them). It names build identity only. A code constant, equal on
    # both roles by construction, so the train can read it through the edge;
    # this is the key that tells a stale box from a refreshed one (learnings
    # 780, 794, 1186). Probed by the release train and read by nothing else
    # (#306). No default, as above. Absent on any build before it.
    ban_record_build: int
    # bot_text_build: release-train verification plumbing, not a design
    # mechanism (main._BOT_TEXT_BUILD; 1 = in this build typed text in the
    # api's Discord posts and DMs and in the bot's messages passes one helper
    # once). It names build identity only. A code constant, equal on both
    # roles by construction, so the train can read it through the edge; this
    # is the key that tells a stale box from a refreshed one (learnings 780,
    # 794). Probed by the release train and read by nothing else (#306). No
    # default, as above. Absent on any build before it.
    bot_text_build: int
    # account_deletion_lock_build: release-train verification plumbing, not
    # a design mechanism (main._ACCOUNT_DELETION_LOCK_BUILD; 1 = in this
    # build delete_player_data and the pending_dms writers take their locks
    # in one order, and a deletion that PostgreSQL ends as a deadlock victim
    # runs again within its deadline). It names build identity only. A code
    # constant, equal on both roles by construction, so the train can read
    # it through the edge; the lane adds no route and no key to any answer,
    # and this is the key that tells a stale box from a refreshed one
    # (learnings 780, 794). Probed by the release train and read by nothing
    # else (#306). No default, as above. Absent on any build before it.
    account_deletion_lock_build: int
    # lfp_casual_build: release-train verification plumbing, not a design
    # mechanism (main._LFP_CASUAL_BUILD; 1 = this build admits a casual-only
    # looking-for-players request of a player with ranked off, keeps one
    # cooldown over both kinds, and answers rows naming casual only to a poller
    # that declares the casual kind). It names build identity only. A code
    # constant, equal on both roles by construction, so the train can read it
    # through the edge; this is the key that tells a stale box from a
    # refreshed one (learnings 780, 794, 1186). Probed by the release train
    # and read by nothing else (#306). No default, as above. Absent on any
    # build before it.
    lfp_casual_build: int
    # review_calibrate_build: release-train verification plumbing, not a
    # design mechanism (main._REVIEW_CALIBRATE_BUILD; 1 = this build carries
    # the counting tool backend/api/review_calibrate.py, which the app does
    # not import). It names build identity only. A code constant, equal on
    # both roles by construction, so the train can read it through the edge;
    # the tool has no route, so this is the key that tells a stale box from a
    # refreshed one (learnings 780, 794, 1186). Probed by the release train
    # and read by nothing else (#306). No default, as above. Absent on any
    # build before it.
    review_calibrate_build: int
    # session_stats_build: the build marker of the session report's play figures
    # (SESSION-STATS-1), release-train verification plumbing, not a design
    # mechanism (main._SESSION_STATS_BUILD; 1 = this build attaches the measured
    # play figures to a session report asked for with stats=1). It names build
    # identity only. A code constant, equal on both roles by construction, so the
    # train can read it through the edge; the figures show only in such a report,
    # so this is the key that tells a stale box from a refreshed one (learnings
    # 780, 794, 1186). Probed by the release train and read by nothing else
    # (#306). No default, as above. Absent on any build before it.
    session_stats_build: int
    # build_manifest: the SHA-256 of the build-manifest.json this image's build
    # wrote (build_manifest.py: the build context's digest and the identity of
    # every installed wheel and .deb), "absent" when the process was not
    # started from a built image, "refused" when the file is missing a part or
    # an identity differs from requirements.lock / apt.lock. Equal on both
    # roles when both run one build. No default, as above.
    build_manifest: str
    # review_eval: 8 hex of the review code's file digest
    # (review_rules.review_eval: card_measures.py, identity_clock_measures.py,
    # review_boot.py, review_measures.py and review_rules.py, by file). Equal
    # on both roles; the build discriminator
    # through the edge. No default, as above.
    review_eval: str
    # review_rules: the loaded review rules revision id, or "absent" (none
    # staged) or "refused" (the staged one failed a check). It reads the id
    # only, never anything about the revision's contents. No default.
    review_rules: str
    # identity_clock_evidence: 1 when this build registers the three
    # identity-clock routes (main._identity_clock_health_word), else 0.
    # DERIVED on every request; equal on both roles. No default.
    identity_clock_evidence: int
    # conn_ranges: the loaded offline range-list revision id, or "absent"
    # (none staged) or "refused" (the staged one failed a check). The id
    # only; never anything about the list's contents or any address. No
    # default.
    conn_ranges: str
    # alt_signals_build: release-train verification plumbing, not a design
    # mechanism (main._ALT_SIGNALS_BUILD; 1 = this build may record the
    # alternate-account signals at a verified sign-in while a key is loaded,
    # deletes them with the account, and runs their retention pass on the
    # primary). It names build identity only. A code constant, equal on both
    # roles by construction, so the train can read it through the edge.
    # Probed by the release train and read by nothing else (#306). No
    # default, as above. Absent on any build before it.
    alt_signals_build: int
    # alt_signals_key: the loaded signal key's id, or "absent" (none set) or
    # "refused" (the value set failed its check): alt_signals.key_word(). The
    # id only, never the key. In memory, so both arms answer it. No default.
    alt_signals_key: str
    # alt_ban_build: release-train verification plumbing, not a design
    # mechanism (main._ALT_BAN_BUILD; 1 = this build carries ALT-BAN-1: the
    # region reader, and the recording of a verified connection of an account
    # under an active ban, kept while the ban stands). Build identity only. A
    # code constant, equal on both roles by construction. Probed by the release
    # train and read by nothing else (#306). No default. Absent before it.
    alt_ban_build: int
    # price_attest_build: release-train verification plumbing, not a design
    # mechanism (main._PRICE_ATTEST_BUILD; 1 = this build compares an attested
    # price on /shop/purchase for every kind of item). Build identity only. A
    # code constant, equal on both roles by construction. Probed by the release
    # train and read by nothing else (#306). No default. Absent before it.
    price_attest_build: int
    # ban_mail_build: release-train verification plumbing, not a design
    # mechanism (main._BAN_MAIL_BUILD; 1 = this build carries BAN-MAIL-1: the
    # ban session's mint, its three routes and the appeal). Build identity
    # only. A code constant, equal on both roles by construction. Probed by the
    # release train and read by nothing else (#306). No default.
    ban_mail_build: int
    # query_text_build: release-train verification plumbing, not a design
    # mechanism (main._QUERY_TEXT_BUILD; 1 = this build refuses a caller-sent
    # value no text bind can carry before any statement binds it, on the routes
    # main's marker comment names). Build identity only. A code constant, equal
    # on both roles by construction; probed by the release train alone (#306). No default.
    query_text_build: int
    # storable_text_build: release-train verification plumbing, not a design
    # mechanism (main._STORABLE_TEXT_BUILD; 1 = this build refuses a NUL or a
    # lone surrogate in the path, the query or a JSON body's strings at the
    # edge). Build identity only. A code constant, equal on both roles by
    # construction; probed by the release train alone (#306). No default.
    storable_text_build: int
    # void_counters_build: release-train verification plumbing, not a design
    # mechanism (main._VOID_COUNTERS_BUILD; 1 = a void on this build takes its
    # game out of the stored streaks, records and title ladders; 2 = with REVERSALS). Build
    # identity only. A code constant, equal on both roles by construction;
    # probed by the release train alone (#306). No default.
    void_counters_build: int
    # cheat_tab_build: release-train verification plumbing, not a design
    # mechanism (main._CHEAT_TAB_BUILD; 1 = this build serves the mod's Cheats
    # tab: seven admin-signed reads under /api/v1/admin/cheat-tab/). Build
    # identity only. A code constant, equal on both roles by construction;
    # probed by the release train alone (#306). No default.
    cheat_tab_build: int
    # report_intake_build: release-train verification plumbing, not a design
    # mechanism (main._REPORT_INTAKE_BUILD; 1 = this build carries the report
    # intake batch: the sample rule, the games' points totals, one record a
    # played game). Build identity only. A code constant, equal on both roles
    # by construction; probed by the release train alone (#306). No default.
    report_intake_build: int
    # player_reports_build: release-train verification plumbing, not a design
    # mechanism (main._PLAYER_REPORTS_BUILD; 1 = landing 2: the player reports and
    # the rest of its batch; 2 = with the report mends). Build identity only. A
    # code constant, equal on both roles by construction; probed by the
    # release train alone (#306). No default.
    player_reports_build: int
    # small_server_build: release-train verification plumbing, not a design
    # mechanism (main._SMALL_SERVER_BUILD; 1 = small batch 1, 2 = with the speed batch,
    # 3 = with small batch 2, 4 = with small batch 3). Build identity only. A code constant, equal
    # on both roles by construction; probed by the release train alone (#306). No default.
    small_server_build: int
    # seen_play_build: release-train verification plumbing, not a design
    # mechanism (main._SEEN_PLAY_BUILD; 1 = this build stores a 1v1 report's
    # seen_* values, migration 449, and shows them in the session report).
    # Build identity only. A code constant, equal on both roles by
    # construction; probed by the release train alone (#306). No default.
    seen_play_build: int
    # team_evidence_build: release-train verification plumbing, not a design
    # mechanism (main._TEAM_EVIDENCE_BUILD; 1 = this build has the five
    # team-game evidence routes; whether they store is the runtime switch
    # team_evidence_accept). Build identity only. A code constant, equal on
    # both roles by construction; probed by the release train alone (#306).
    # No default.
    team_evidence_build: int
    # evidence_mends_build: release-train verification plumbing, not a design
    # mechanism (main._EVIDENCE_MENDS_BUILD; 1 = this build has the mends of the
    # fair-play records' judging, posting and pages that came after rule set 5's
    # server part). Build identity only. A code constant, equal on both roles by
    # construction; probed by the release train alone (#306). No default.
    evidence_mends_build: int
    # tournament_build: release-train verification plumbing, not a design
    # mechanism (main._TOURNAMENT_BUILD; 1 = this build carries the tournament
    # batch of 22 Dec 2026, named at the constant). Build identity only. A
    # code constant, equal on both roles by construction; probed by the
    # release train alone (#306). No default.
    tournament_build: int
    # ban_region_file: geo_region.file_word(): "absent" (no file staged),
    # "refused" (the staged one failed a check), the build month (YYYY-MM, UTC)
    # or "pending" (main._ban_region_word: not read within 0.5 s). Nothing of
    # the file's records. No default.
    ban_region_file: str
    # evidence_forget: what is owed of deleted accounts' fair-play records, in
    # numbers (evidence_forget.health_word); "not_run" until this process's
    # worker ran, so always on the standby. No default.
    evidence_forget: str
    # Which ROLE answered. Before this, /health was byte-identical on the
    # primary and on the read standby -- same status, same version, same
    # database -- so nothing on the network could tell a box that SKIPS writes
    # from one that performs them, and the only way to find out was to exec
    # into the container. A failover lever pointed at that signal would happily
    # move all traffic onto the replica with every probe still green.
    #
    # That is the same defect shape as the boot banner it complements: an
    # absence cannot distinguish "read replica" from "old build that predates
    # the flag". This field makes the role a POSITIVE signal at runtime, the
    # banner does it at boot, and neither relies on the absence of anything.
    #
    # Deliberately on the UNAUTHENTICATED health path rather than an admin
    # route: the consumer is monitoring and failover, which must be able to ask
    # this without holding a credential, and the disclosure is a topology fact
    # about a box that is not individually reachable from the internet (the
    # edge fronts both). Health endpoints that hide operational truth to save a
    # byte of disclosure are how the wrong box gets promoted.
    replica: bool = False


# ── Queue ─────────────────────────────────────────────────────

class QueueJoinRequest(BaseModel):
    """Request to join the ranked queue."""
    steam_id: str = Field(..., max_length=20)
    display_name: str | None = Field(None, max_length=64)
    region: str | None = Field(None, max_length=8)
    # Aug 15 item 5: Photon's cached best-region ("home") — distinct from
    # `region` (the live CloudRegion snapshot, which region-churn/offline
    # states make wrong or empty). Optional so pre-1.38.7 clients keep
    # working; the room-region pick prefers two AGREEING home regions.
    home_region: str | None = Field(None, max_length=8)
    ranked_only: bool = False
    # Sept 7 item 3: the client's own Photon ping map ({"us": 42, ...})
    # and how many seconds old it was when the join was sent. Typed
    # loosely on purpose: a malformed map must not 422 the join —
    # main._region_pings_validate refuses it and the row stores NULL.
    # Absent from clients that predate the sweep.
    region_pings: Any | None = None
    region_pings_age_s: Any | None = None


class QueuePollResponse(BaseModel):
    """Response from polling the queue."""
    status: str  # searching, matched, ready_join, not_in_queue, expired
    wait_time: int = 0
    queue_size: int = 0
    elo_range: int = 0
    # Sept 12: the 1v1 window has no rating bound after 120 s; elo_range then
    # carries the old cap for clients that print it verbatim.
    elo_unbounded: bool = False
    opponent_steam_id: str | None = None
    opponent_name: str | None = None
    opponent_rating: float | None = None
    opponent_ready: bool = False
    # Whether the server holds THIS player as ready, from the row the same
    # poll read under its lock (false in the poll that forms the pair: it has
    # just written the row so). Set in `matched` and `ready_join`; null in
    # every other status, where there is no match to be ready for. A client
    # that finds it missing or null was not told and keeps what it shows.
    my_ready: bool | None = None
    room_name: str | None = None
    photon_region: str | None = None
    # Pre-created ranked_series id (ready_join only) — lets the poll-path client
    # set ActiveRankedSeriesId just like the /queue/ready both_ready path, so
    # live-points reporting + bet locking work for poll-discovered matches too.
    series_id: str | None = None
    # Bug 200 (Aug 11): the resumed BO3 tally, carried alongside series_id.
    # Setting ActiveRankedSeriesId from series_id closes the
    # IsNullOrEmpty(ActiveRankedSeriesId) gate on both /series/preflight
    # arming sites, and the preflight "exists" branch is the only other place
    # the client can learn a resumed score — so a series resumed through the
    # queue rendered 0-0 on the in-match HUD. Field names and perspective
    # semantics MIRROR that preflight response exactly, so the client adopts
    # with one shared helper instead of a divergent second copy (#330).
    # Old clients ignore these; a new client against an old server sees None
    # and behaves exactly as before. Safe in both skew directions.
    p1_steam_id: str | None = None
    p2_steam_id: str | None = None
    p1_wins: int = 0
    p2_wins: int = 0
    # Room rules (migration 306, ready_join only): the frozen {ff, sc, src}
    # record and the exact `cr_rules` room-prop string the creator stamps and
    # every joiner compares. Old clients ignore both; absent = defaults.
    rules: dict | None = None
    rules_prop: str | None = None


class QueueDeclineRequest(BaseModel):
    """Request to decline a matched opponent."""
    steam_id: str = Field(..., max_length=20)
    opponent_steam_id: str = Field(..., max_length=20)


# ── Achievements ──────────────────────────────────────────────

class AchievementUnlockRequest(BaseModel):
    """Request to unlock an achievement."""
    steam_id: str = Field(..., max_length=20)
    achievement_key: str = Field(..., max_length=64)
    match_id: str | None = None  # optional match reference
    hmac_signature: str | None = None  # 'achievement:{steam_id}:{key}' — gates the gold payout (F1)


class AchievementEntry(BaseModel):
    """One achievement for a player."""
    achievement_key: str
    unlocked_at: datetime | None = None
    unlocked: bool = False
    # Server-side display name from ACHIEVEMENT_DEFS. The Compare tab reads this
    # to label its grid; without it the client prettifies the raw key and renamed
    # achievements regress to their key name ("regicide" -> "Regicide", bug #44).
    name: str | None = None
    # Steam-style global unlock rate: percent of all (non-deleted) players who
    # have this achievement. Cached server-side ~5 min; 0.0 when unknown.
    global_pct: float = 0.0
    # Gold paid on unlock (v1.32). Server truth from _achievement_gold(),
    # which reads ACHIEVEMENT_GOLD_OVERRIDES: values run from the 100 default
    # through the 300/500 tiers to 1000 for the slayers. The six FFA keys sit
    # on those same tiers (two at 100, two at 300, two at 500; priced
    # 2026-08-07) after shipping unpaid for one day — the second time this
    # comment has needed correcting, so read the table, not a restatement.
    #
    # The default below stays 100 only for OLD servers that omit the field;
    # a modern response always carries the real number.
    gold: int = 100

    model_config = {"from_attributes": True}


class AchievementListResponse(BaseModel):
    """All achievements for a player."""
    steam_id: str
    achievements: list[AchievementEntry]


# ── Bug reports (v1.26.7) ─────────────────────────────────────

# The log-bundle ceiling, in CHARACTERS, pre-gzip. Named because there are
# THREE different clamps on BugReportRequest below -- 64 for the short
# identity fields, 8000 for the free-text ones and this one for the log --
# and a plan citing the wrong one of them is what this constant exists to
# stop. backend/api/auto_logs.py imports it so the automatic upload and the
# bug form cannot end up with two different ideas of how much log fits.
BUG_REPORT_LOG_MAX_CHARS = 12_000_000


class BugReportRequest(BaseModel):
    """In-game bug report submission. log_text is optional plain-text — server
    gzips it before persisting to disk.

    IMPORTANT: oversized fields are TRUNCATED, never rejected. A hard Pydantic
    max_length makes FastAPI return 422 Unprocessable Entity before the handler
    runs, so a player with a verbose log (a 2v2 session with diagnostic spam can
    blow past 12MB) couldn't file a bug at all — the exact failure SpicyPeppersauce
    hit. We accept whatever they send and clamp it, keeping the TAIL of the log
    (most recent events matter most for debugging) and the head of text fields."""
    steam_id: str = Field(..., max_length=64)
    display_name: str | None = Field(None, max_length=200)
    mod_version: str | None = Field(None, max_length=64)
    game_version: str | None = Field(None, max_length=64)
    severity: str = Field("medium", max_length=64)   # low | medium | high | crash
    category: str = Field("other", max_length=64)    # ui | gameplay | network | other
    description: str = Field(..., min_length=1)       # no upper cap here — clamped in validator
    repro_steps: str | None = None
    log_text: str | None = None  # no Pydantic cap — clamped to the tail in the validator below

    @field_validator("steam_id", "display_name", "mod_version", "game_version",
                     "severity", "category", mode="before")
    @classmethod
    def _clamp_short(cls, v, info):
        # Clamp short string fields to a safe length instead of letting an
        # over-length value trip max_length → 422: a report is stored with a
        # shortened field, never lost for it. The width is the column's
        # (bug_reports.display_name holds 64).
        # ZERO-BYTE-2: NUL characters and lone surrogates out first, then the
        # credential rule (below), then the cut. steam_id is never cleaned: the
        # route refuses it (422) before its first bind, and a lone surrogate is a
        # NUL here so the bound above can measure it (stx_held).
        v = _schema_stx.stx_held(v) if info.field_name == "steam_id" or not isinstance(v, str) else _schema_logred.redact_credentials(_schema_stx.stx_clean(v))
        width = 32 if info.field_name in ("mod_version", "game_version") else 64    # those two columns hold 32
        return v[:width] if isinstance(v, str) else v

    # THE CREDENTIAL RULE RUNS HERE, BEFORE EACH CLAMP (log_redaction.py). This
    # is where the text of a bug report is first received, and the clamps below
    # are its first cut: a Steam session ticket that straddles one can keep,
    # after a head cut, a head of its value shorter than the rule's 32
    # characters, and after the log's tail cut, its value without its label.
    # Either way the rule no longer recognises what survives, and what survives
    # is part of the credential. So the rule runs over the text as sent, then
    # the cut. NUL characters and lone surrogates come out before the rule
    # (ZERO-BYTE-2): one of them inside a label or a value would hide the ticket
    # from it, and reading past them joins the two halves again.
    # It runs on the event loop, where FastAPI has just decoded the body: over a
    # 12 MB log, 6.6 ms with no ticket and 15.9 ms with one, against 38.6 ms for
    # the JSON decode of the same body (measured on a development seat, 2026-09-25).

    @field_validator("description", "repro_steps", mode="before")
    @classmethod
    def _clamp_text(cls, v, info):
        # Keep the HEAD of free-text fields (the user's own words come first).
        if isinstance(v, str):
            # NUL characters and lone surrogates out first (ZERO-BYTE-2). An empty description would be refused, the log
            # with it, so one that held nothing else says so; steps that held nothing else are no steps.
            v = _schema_stx.stx_clean_kept(v) if info.field_name == "description" else _schema_stx.stx_clean(v)
            v = _schema_logred.redact_credentials(v)    # the rule, over the text as sent
            if len(v) > 8000:
                v = v[:8000]                            # then the head is kept
        return v

    @field_validator("log_text", mode="before")
    @classmethod
    def _clamp_log(cls, v):
        # Keep the TAIL of the log — the most recent events are what matter for a
        # bug report. BUG_REPORT_LOG_MAX_CHARS pre-gzip, applied as a truncation
        # and not as a 422-triggering hard cap -- AFTER the credential rule, so
        # a ticket straddling the cut is never stored in part.
        if isinstance(v, str):
            v = _schema_stx.stx_clean_kept(v)           # NUL characters and lone surrogates out first (ZERO-BYTE-2)
            v = _schema_logred.redact_credentials(v)    # the rule, over the log as sent
            if len(v) > BUG_REPORT_LOG_MAX_CHARS:
                v = v[-BUG_REPORT_LOG_MAX_CHARS:]       # then the tail is kept
        return v


class BugReportSummary(BaseModel):
    """Listed in /api/v1/bug-reports for admin triage."""
    id: str
    bug_number: int
    created_at: datetime
    steam_id: str | None
    display_name: str | None
    mod_version: str | None
    severity: str
    category: str
    status: str
    description: str
    has_log: bool
    log_bytes: int | None
    # WHAT PUT THE ROW HERE: 'report' = a player filed it from the F5 form,
    # 'auto' = the automatic post-match log upload wrote it (migration 336).
    # Carried so admin triage can tell the two apart. Without it they are
    # indistinguishable in the list, while every triage affordance the pane
    # offers -- a status change, a comment -- reads as acting on a ticket a
    # player filed and is waiting on an answer to.
    #
    # Appended last and defaulted, and the default buys exactly ONE thing: an
    # older admin CLIENT ignores the extra key. It buys nothing against a
    # database without the column. `list_bug_reports` names `kind` in its raw
    # SELECT, so on a box whose 336 has not run that statement fails and the
    # list does not render at all -- a default on the response model cannot
    # supply a column the query never got back. MIGRATION 336 GOES FIRST AND
    # THAT IS MANDATORY; 336's own header carries the order and the full
    # reader/writer inventory. An earlier version of this comment offered the
    # reverse order as survivable, which reads as permission to deploy the api
    # first. It is not restated here in its own words on purpose: the standing
    # check that keeps this sentence honest reads the whole block and does not
    # model retraction, so a quoted wrong claim is indistinguishable from a
    # made one (#666).
    kind: str = "report"


class BugReportEventEntry(BaseModel):
    """One row in a bug report's activity timeline."""
    id: str
    actor_steam_id: str | None = None
    actor_name: str
    event_type: str
    old_status: str | None = None
    new_status: str | None = None
    comment: str | None = None
    created_at: datetime


class BugReportStatusRequest(BaseModel):
    """Admin POST body for /api/v1/bug-reports/{id}/status."""
    admin_steam_id: str
    hmac_signature: str | None = None
    new_status: str  # open | triaged | resolved | wontfix | dupe
    comment: str | None = None


class BugReportCommentRequest(BaseModel):
    """Admin POST body for /api/v1/bug-reports/{id}/comment."""
    admin_steam_id: str
    hmac_signature: str | None = None
    comment: str


class BugReportInternalCommentRequest(BaseModel):
    """Internal-only POST body (no HMAC; the route requires X-Internal-Key,
    from any address) for triage notes. actor_name is free-form."""
    actor_name: str
    comment: str


class BugReportUserCommentRequest(BaseModel):
    """Bot-only POST body: a reporter replies to their OWN ticket via a Discord
    DM. The route requires X-Internal-Key, which the bot holds; ownership is
    verified server-side by matching discord_id to the report's reporter."""
    discord_id: str
    comment: str


# ── Tournaments (Phase 1: sync single-elim BO3) ────────────────

class TournamentSignupRequest(BaseModel):
    steam_id: str
    display_name: str | None = None
    region: str | None = None  # Photon region the client is currently on
    # Sync signups must state which offered start slots they can make (>= 1);
    # recorded as the player's time votes in the same transaction. Ignored
    # for async tournaments and by unsignup (which shares this schema).
    slot_ts: list[datetime] = []
    # Unsignup only (ignored by signup): leaving a LOCKED tournament rewrites
    # the player's own bracket (speculative promotion or bye_auto) and
    # re-signup after lock is refused, so unsignup answers 409 unless the
    # caller states the decision with this flag. The flag is not a
    # credential: a locked withdrawal also requires X-Internal-Key, so in
    # practice it comes only from the bot's availability-check "No", whose
    # clicker the bot verifies first. The game client never sends it; its
    # Leave button is offered only during voting, so a locked leave from
    # the client is a stale panel, not a decision.
    confirm_locked_leave: bool = False
    # The CLICKER's Discord id, sent by the bot with every availability-
    # check withdrawal. Unsignup checks it against the player's CURRENT
    # Discord link with a FOR UPDATE read inside the withdrawal transaction:
    # REQUIRED for a locked withdrawal; for a voting-phase internal
    # withdrawal it is checked whenever supplied, and an absent one is
    # accepted so a bot one release behind keeps working while the two
    # deploy. The bot's own clicker check is a separate, earlier request,
    # and a relink can commit between the two.
    discord_id: str | None = None


class TournamentTimeVoteRequest(BaseModel):
    steam_id: str
    slot_ts: list[datetime]  # replaces player's entire vote set


class TournamentForceVoteRequest(BaseModel):
    steam_id: str


class TournamentReadyRequest(BaseModel):
    steam_id: str


class TournamentSignupEntry(BaseModel):
    signup_id: UUID
    steam_id: str
    display_name: str
    signed_up_at: datetime
    is_speculative: bool
    seed: int | None
    penalty_at_signup: float
    ready: bool
    forfeited: bool
    placed_rank: int | None
    progress_label: str | None = None  # "WB R2" / "LB R3" / "eliminated R2" / "CHAMPION" etc.
    # Aug 17 bracket-clarity batch: identity for the signups list + bracket
    # cells. rating = cached_elo_at_lock once seeded (stable, matches the
    # seeds), live glicko before lock. Title resolves through
    # _display_title_sync (#111) with the podium maps wired (round-2 f15),
    # so dynamic skus — rank AND podium — render their live form.
    rating: int | None = None
    title: str | None = None
    title_color: str | None = None


class TournamentMatchEntry(BaseModel):
    match_id: UUID
    round: int
    bracket_side: str
    slot_idx: int
    p1_signup_id: UUID | None
    p2_signup_id: UUID | None
    p1_display_name: str | None
    p2_display_name: str | None
    prereq_match_ids: list[UUID]
    is_bye: bool
    status: str
    series_id: UUID | None
    winner_signup_id: UUID | None
    p1_series_wins: int | None
    p2_series_wins: int | None
    ready_deadline_at: datetime | None
    deadline_at: datetime | None = None
    started_at: datetime | None
    ended_at: datetime | None
    photon_room_name: str | None = None


class TournamentTimeSlotTally(BaseModel):
    slot_ts: datetime
    votes: int


class TournamentNoshowFacts(BaseModel):
    last_ready_ts: int | None
    checkin_answer: str | None
    checkin_ts: int | None
    extension_ts: int | None
    series_wins: int


class TournamentNoshowAskMine(BaseModel):
    ask_id: UUID
    match_id: UUID
    state: str
    short: bool                    # the ten-minute form of a tournament with a start time
    ask_until: datetime
    organizer_until: datetime | None
    my_choice: str | None          # "self" / "opponent"
    opponent_answered: bool        # that the opponent answered, never what
    my_facts: TournamentNoshowFacts
    opponent_facts: TournamentNoshowFacts


class TournamentCurrentResponse(BaseModel):
    tournament_id: UUID | None
    status: str | None
    kind: str | None
    default_start_ts: datetime | None
    scheduled_start_ts: datetime | None
    lock_at: datetime | None
    voting_closes_at: datetime | None
    started_at: datetime | None
    ended_at: datetime | None
    min_players: int
    max_players: int
    # Prizes scale with confirmed player count (July 17 round 2): live count
    # while voting, locked snapshot afterward. Flat ints — the mod's manual
    # parser reads scalars.
    prize_players: int = 0
    prize_gold_1: int = 0
    prize_gold_2: int = 0
    prize_gold_3: int = 0
    prize_xp_1: int = 0
    prize_xp_2: int = 0
    prize_xp_3: int = 0
    signups: list[TournamentSignupEntry]
    matches: list[TournamentMatchEntry]
    my_signup_id: UUID | None
    my_votes: list[datetime]
    my_force_vote_at: datetime | None
    my_ready: bool
    my_penalty_pct: float
    my_discord_linked: bool
    time_slot_options: list[datetime]
    # Tallies are public during voting (mandatory-vote coordination).
    time_slot_tallies: list[TournamentTimeSlotTally]
    force_vote_count: int
    photon_region: str | None = None
    # The caller's own open ask after an unplayed match (tournament_noshow.my_ask),
    # else null. A shipped client ignores the key.
    my_noshow_ask: TournamentNoshowAskMine | None = None


class TournamentHistoryEntry(BaseModel):
    tournament_id: UUID
    kind: str
    format: str
    ended_at: datetime | None
    prize_tier: str | None
    winner_display_name: str | None
    runner_up_display_name: str | None
    third_place_display_name: str | None
    signup_count: int


class TournamentPenaltyResponse(BaseModel):
    steam_id: str
    cached_penalty_pct: float
    signups_90d: int
    missed_90d: int
    no_show_last_at: datetime | None


# ── 2v2 Ranked ────────────────────────────────────────────────

class TeamQueueJoinRequest(BaseModel):
    steam_id: str = Field(..., max_length=20)
    display_name: str | None = Field(None, max_length=64)
    region: str | None = Field(None, max_length=8)
    queue_type: str | None = Field(None, max_length=8)  # 'auto' (default) or 'manual'
    # Stage 2 readmission (V3 S1 step 1): the client's capability list, "rjs1"
    # when every Stage 2 patch attached at boot; stored on the queue row
    # (bounded to the column there, so a longer list never refuses a join).
    caps: str = ""


class TeamQueueMember(BaseModel):
    """One occupant of the queue or a locked match. Surface for the F5 tab."""
    steam_id: str
    display_name: str
    rating: int
    region: str | None = None
    team_assigned: int | None = None  # 1, 2, or null while still searching
    # Balancer transparency — surfaced so the F5 tab can show the user
    # whether the matchmaker used 2v2 elo or fell back to 1v1 elo.
    using_fallback_rating: bool = False
    balance_rating: int = 0           # the rating the balancer actually used
    completed_series: int = 0         # 2v2 series count at queue join time
    ready: bool = False               # per-slot ready flag for the lock-in prompt


class TeamQueuePollResponse(BaseModel):
    """
    Polled by all four would-be participants; the response shape is union-flat.
    Status semantics match the 1v1 queue:
      searching        — still pooling, queue_count = N/4
      matched          — locked, balancer ran, ready-up window open
      ready_join       — both teams readied, room name + region populated
      not_in_queue     — never joined or removed/expired
      expired          — timed out before lock
    """
    status: str
    queue_count: int = 0  # 0..4
    elo_range: int = 0
    series_id: str | None = None
    team_assigned: int | None = None
    teammates: list[TeamQueueMember] = Field(default_factory=list)
    opponents: list[TeamQueueMember] = Field(default_factory=list)
    room_name: str | None = None
    room_region: str | None = None
    match_age_seconds: int = 0
    my_ready: bool = False  # the polling player's own ready flag
    # Room rules (migration 306, ready_join only) — see QueuePollResponse.
    rules: dict | None = None
    rules_prop: str | None = None
    # Stage 2 readmission (V3 S1 step 2): the hold flag the series row latched
    # for room_name, a property of the room this answer names, so it rides on
    # the ready_join answer only (no room, no key: a matched or relocked
    # answer names none) and only for a caller whose own queue row carries the
    # rjs1 token, read in the statement that reads the flag. The client pins
    # (room, hold, mode, series, roster = this player, teammates, opponents)
    # from that answer. None = not asked: the serializer below leaves the key
    # off the wire, so any other caller, the released client among them, reads
    # byte for byte what trunk answers (bar BV-A, the trunk oracle); a Stage 2
    # caller reads True or False.
    hold: bool | None = None

    @model_serializer(mode="wrap")
    def _hold_only_when_asked(self, handler):
        out = handler(self)
        if isinstance(out, dict) and out.get("hold") is None:
            out.pop("hold", None)
        return out


# ── Advisory observations: a value its field refuses is "not recorded" ──────

def _not_recorded_when_invalid(value, handler):
    """Run the field's own declaration (its type, bound or length) on
    `value`; a value it refuses becomes None. A value it accepts comes back
    exactly as the declaration alone would make it."""
    try:
        return handler(value)
    except ValidationError:
        return None


# ONE rule per advisory field of a report, all with one result: the value is
# taken as None, "not recorded" (NULL in the row, #257), and the report is
# validated, settled and answered as one without that field.
#   a number   null_scalars_over_bound (type, bound, finite, its rate pair; a
#              whole match_duration outside its bounds: _length_or_not_known);
#   a stream   _sample_stream_ceiling (the *_SAMPLE_FIELDS lists) or, for the
#              FFA scoring timeline, _ffa_timeline_rule;
#   the rest   NotRecordedWhenInvalid, below: a telemetry block that is no
#              object, and death_times, whose seconds may carry decimals.
# A field stands under exactly one of them (test_observation_not_recorded.py's
# census). Every signed or required field keeps its declaration and its 422.
# NotRecordedWhenInvalid goes in the field's Annotated type with the bound in
# its Field(...): pydantic applies the Field's constraints inside the wrap, so
# the bound is written once, at the field. What any rule emptied is named by
# not_recorded_fields, the one list of names (main._log_not_recorded).
NotRecordedWhenInvalid = WrapValidator(_not_recorded_when_invalid)


def carries_not_recorded_rule(info) -> bool:
    """True when the FieldInfo `info` carries NotRecordedWhenInvalid."""
    return any(getattr(m, "func", None) is _not_recorded_when_invalid
               for m in info.metadata)


NOTHING_RECORDED = ("", SAMPLE_DIALECT)   # a stream the client sends when it measured nothing: no value


def without_nulls(node: Any) -> Any:
    """`node`, a decoded report, without its keys whose value is None, at
    every depth. For comparing two kept copies of a report: a copy is the dump
    of the build that kept it, so a copy from before a field of KEPT_BEFORE
    came lacks it and a later one holds it as null (a field that came after
    those is in no copy without its value: KeptReport). In the reports that
    are kept (2v2 and FFA) every field that may be null is null by default, so
    both say one thing. Every other value stays: 0, false, "", an empty list
    or object, and a null that is an element of a list."""
    if isinstance(node, dict):
        return {k: without_nulls(v) for k, v in node.items() if v is not None}
    if isinstance(node, list):
        return [without_nulls(v) for v in node]
    return node


def not_recorded_fields(model: BaseModel, sent: Any, prefix: str = "") -> list[str]:
    """The dotted names ("t1a_telemetry.kills", "players[2].telemetry",
    "local_ping_avg") of the fields `model` holds as None although `sent`, the
    decoded body it was validated from, carried a value for them: what the
    rules of this module took as not recorded, read off what they did, so a
    rule added later needs no second list. A stream of nothing
    (NOTHING_RECORDED) is no value; the other words the client has for "not
    measured" (-1 in the 1v1 damage figures, 0, null, a key left out) are kept
    or absent, so they are never named. Names only, never a value. A `sent`
    that is not a dict names nothing."""
    out: list[str] = []
    if not isinstance(sent, dict):
        return out
    for name in type(model).model_fields:
        if name not in sent:
            continue
        held, given = getattr(model, name, None), sent[name]
        if held is None:
            if given is not None and given not in NOTHING_RECORDED:
                out.append(prefix + name)
        elif isinstance(held, BaseModel):
            out.extend(not_recorded_fields(held, given, f"{prefix}{name}."))
        elif isinstance(held, list) and isinstance(given, list) and len(held) == len(given):
            for i, (h, g) in enumerate(zip(held, given)):
                if isinstance(h, BaseModel):
                    out.extend(not_recorded_fields(h, g, f"{prefix}{name}[{i}]."))
    return out


class TeamPlayerTelemetry(KeptReport):
    """Per-player 2v2 telemetry (July 22, migration 142); since migration 403
    the 1v2 seat blob too, and the FFA entry's telemetry. Advisory — NOT in
    any HMAC. The reporter's own slot comes from its counters; the other
    slots from each peer's cr_gstats Photon prop. Bounds mirror MatchReport's
    so a crafted value can't overflow a column and 500 the submit; a value
    its field's rule refuses is stored as NULL and never refuses the report."""
    KEPT_BEFORE: ClassVar[frozenset] = frozenset((
        "fps_timeline ping_timeline ping_avg hit_timeline block_timeline damage_dealt_timeline "
        "bullets_fired bullets_hit blocks_activated blocks_successful keys_pressed active_seconds "
        "damage_dealt kills deaths kill_timeline death_times").split())
    fps_timeline: str | None = Field(None, max_length=512)
    ping_timeline: str | None = Field(None, max_length=512)
    ping_avg: int | None = Field(None, ge=0, le=30000)
    hit_timeline: str | None = Field(None, max_length=1024)
    block_timeline: str | None = Field(None, max_length=1024)
    # Aug 7 — cumulative damage-dealt CSV, matching the column migration 201
    # adds to team_match_telemetry. None from clients that predate it; NULL is
    # "not recorded", which is a different fact from a real zero (#257).
    damage_dealt_timeline: str | None = Field(None, max_length=1024)
    # SR-CEIL: the rule for a sample (sample_stream_over_ceiling).
    check_sample_ceiling = field_validator(*TEAM_SAMPLE_FIELDS, mode="before")(_sample_stream_ceiling)
    null_over_bound = model_validator(mode="before")(null_scalars_over_bound)   # SR-CEIL: scalars
    bullets_fired: int | None = Field(None, ge=0, le=1000000)
    bullets_hit: int | None = Field(None, ge=0, le=1000000)
    blocks_activated: int | None = Field(None, ge=0, le=1000000)
    blocks_successful: int | None = Field(None, ge=0, le=1000000)
    # The stricter count of the same blocks, and the presses it is counted
    # against, which blocks_activated is not (migration 520): stored for 2v2
    # and FFA. A 1v2 report may carry them and no row of 1v2 holds them.
    blocks_strict: int | None = Field(None, ge=0, le=1000000)
    blocks_strict_presses: int | None = Field(None, ge=0, le=1000000)

    @field_validator("blocks_strict", "blocks_strict_presses", mode="before")
    @classmethod
    def _strict_whole(cls, v):
        """As in 1v1: only a whole number is a count; the bound is the field's."""
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    keys_pressed: int | None = Field(None, ge=0, le=10000000)
    active_seconds: float | None = Field(None, ge=0, le=86400)
    # Ask 9 (Nov 2026, migration 403): the combat facts every mode's session
    # report needs on every slot, so the report has ONE data model instead of a
    # 1v1 shape the other modes only partly fill. Advisory, outside every HMAC
    # canonical; None from clients that predate them, and NULL in the row is
    # "not recorded", never zero (#257). damage_dealt is this player's total
    # (the 1v1 and FFA entries already carry theirs); kills and deaths are the
    # reporter's observation of this player (FFA's SIGNED kills stay on the
    # entry); kill_timeline is cumulative on the fps grid like
    # damage_dealt_timeline; death_times is the seconds since match start of
    # each death ("12.4,47.0"; the mod sends whole seconds).
    damage_dealt: int | None = Field(None, ge=0, le=10000000)
    kills: int | None = Field(None, ge=0, le=2000)
    deaths: int | None = Field(None, ge=0, le=2000)
    kill_timeline: str | None = Field(None, max_length=512)
    death_times: Annotated[str | None, NotRecordedWhenInvalid] = Field(None, max_length=512)


class TeamMatchReport(KeptReport):
    """
    Submitted by the lowest-Steam-ID participant after a 2v2 game ends.
    HMAC canonical (11 fields, ':' separated):
      t1a:t1b:t2a:t2b:t1_rounds:t2_rounds:is_ranked:reporter:room_id:winner_team:series_id
    """
    KEPT_BEFORE: ClassVar[frozenset] = frozenset((
        "series_id t1a t1b t2a t2b t1_rounds_won t2_rounds_won t1_points_total t2_points_total winner_team "
        "photon_room_id game_version region match_duration started_at hmac_signature is_ranked "
        "reported_by_steam_id t1a_fps t1b_fps t2a_fps t2b_fps t1a_telemetry t1b_telemetry t2a_telemetry "
        "t2b_telemetry game_id game_id_sig point_timeline point_times t1_game_points t2_game_points").split())
    _as_sent: tuple | None = PrivateAttr(None)   # main._report_as_sent; in no dump
    series_id: str
    t1a: PlayerMatchData
    t1b: PlayerMatchData
    t2a: PlayerMatchData
    t2b: PlayerMatchData
    t1_rounds_won: int = Field(..., ge=0, le=10)
    t2_rounds_won: int = Field(..., ge=0, le=10)
    t1_points_total: int = Field(0, ge=0)
    t2_points_total: int = Field(0, ge=0)
    t1_game_points: int | None = None
    t2_game_points: int | None = None

    @field_validator("t1_game_points", "t2_game_points", mode="before")
    @classmethod
    def _game_points_ints_only(cls, value, info):
        return _game_points_int_or_none(value, info.field_name)
    winner_team: int = Field(..., ge=1, le=2)
    photon_room_id: str | None = Field(None, max_length=64)
    game_version: str | None = Field(None, max_length=32)
    region: str | None = Field(None, max_length=8)
    match_duration: int | None = Field(None, ge=0)
    _length = _length_or_not_known("2v2")
    started_at: datetime | None = None
    hmac_signature: str | None = Field(None, max_length=128)
    is_ranked: bool = True
    reported_by_steam_id: str = Field(..., max_length=20)
    # Per-player FPS averages from each participant's mod (0/None = no data).
    t1a_fps: int | None = Field(None, ge=0, le=10000)
    t1b_fps: int | None = Field(None, ge=0, le=10000)
    t2a_fps: int | None = Field(None, ge=0, le=10000)
    t2b_fps: int | None = Field(None, ge=0, le=10000)
    # July 22 — per-slot telemetry blobs (timelines + hit/block counters).
    # None from old clients; slots whose peer data never reached the reporter
    # are None individually, and so is a blob that is not an object.
    t1a_telemetry: Annotated[TeamPlayerTelemetry | None, NotRecordedWhenInvalid] = None
    t1b_telemetry: Annotated[TeamPlayerTelemetry | None, NotRecordedWhenInvalid] = None
    t2a_telemetry: Annotated[TeamPlayerTelemetry | None, NotRecordedWhenInvalid] = None
    t2b_telemetry: Annotated[TeamPlayerTelemetry | None, NotRecordedWhenInvalid] = None
    # Stage 2 (V3 S5): the advisory game id of a flagged room's report and
    # its separate signature over "game-id:{G}:{reporter}:{room}", outside
    # the frozen eleven-field canonical. None from every other report.
    game_id: str | None = Field(None, max_length=64)
    game_id_sig: str | None = Field(None, max_length=128)
    null_over_bound = model_validator(mode="before")(null_scalars_over_bound)   # SR-CEIL: scalars
    # Ask 9 (migration 403): the game's point events, the pair
    # matches.point_timeline / point_times carries for 1v1 ("1:0,1:1": the two
    # sides' totals after each point; the seconds of each); team 1 is the
    # left side. Advisory, outside the frozen canonical, under the 1v1 pair's
    # rule for a sample.
    point_timeline: str | None = Field(None, max_length=512)
    point_times: str | None = Field(None, max_length=512)
    check_points = field_validator(*POINT_SAMPLE_FIELDS, mode="before")(_sample_stream_ceiling)


class TeamMatchResponse(BaseModel):
    match_id: UUID
    series_id: UUID
    series_status: str  # "active" or "completed"
    series_score: str   # "1-0" / "2-0" / "2-1" — from the reporter's team perspective
    winner_team: int
    rebalance_assignments: dict[str, int] | None = None  # ALWAYS None today (proposal-only server; dormant until the client-side swap ships)
    new_t1a_rating: float | None = None
    new_t1b_rating: float | None = None
    new_t2a_rating: float | None = None
    new_t2b_rating: float | None = None
    message: str = "Team match recorded"


class Team2v2LeaderboardEntry(BaseModel):
    rank: int
    steam_id: str
    display_name: str
    # Bug 342: seen within 3 minutes and not "appear offline" -- decided in
    # SQL from players.last_seen so the edge-routed standby answers it too
    # (the in-process presence map does not replicate).
    is_online: bool = False
    # Item d (Sept 6): not seen for LEADERBOARD_ACTIVE_DAYS days, decided in
    # SQL from players.last_seen (any API contact; is_online reads the heartbeat-only presence_seen_at). Such rows are only
    # returned when the board is fetched with include_inactive=true.
    inactive: bool = False
    rating: int
    rd: int
    # Aug 12 item 2: peak was only reachable through /team/team-stats.
    # Falls back to the current rating when the stored peak is NULL.
    peak_rating: int = 0
    completed_series: int
    series_wins: int
    series_losses: int
    win_rate: float
    level: int = 0
    title: str | None = None
    title_color: str | None = None
    avg_teammate_elo: int = 0
    team_gold_earned: int = 0
    team_xp_earned: int = 0


class Team2v2LeaderboardResponse(BaseModel):
    entries: list[Team2v2LeaderboardEntry]
    total_players: int
    last_updated: datetime


# ── 1v2 (solo vs duo) ────────────────────────────────────────────────
class OvtMatchReport(KeptReport):
    """
    Submitted by the lowest-Steam-ID participant after a 1v2 game ends.
    HMAC canonical (10 fields, ':' separated) — NEW format, distinct from the
    1v1 (7) and 2v2 (11) formats which must never change (hard rule #5):
      solo:duo_a:duo_b:solo_rounds:duo_rounds:is_ranked:reporter:room_id:winner_side:series_id
    """
    KEPT_BEFORE: ClassVar[frozenset] = frozenset((
        "series_id solo duo_a duo_b solo_rounds_won duo_rounds_won solo_points_total duo_points_total "
        "winner_side photon_room_id game_version region match_duration started_at hmac_signature is_ranked "
        "reported_by_steam_id solo_fps duo_a_fps duo_b_fps solo_damage_timeline duo_a_damage_timeline "
        "duo_b_damage_timeline game_id game_id_sig solo_telemetry duo_a_telemetry duo_b_telemetry "
        "point_timeline point_times solo_game_points duo_game_points").split())
    series_id: str
    solo: PlayerMatchData
    duo_a: PlayerMatchData
    duo_b: PlayerMatchData
    solo_rounds_won: int = Field(..., ge=0, le=10)
    duo_rounds_won: int = Field(..., ge=0, le=10)
    solo_points_total: int = Field(0, ge=0)
    duo_points_total: int = Field(0, ge=0)
    solo_game_points: int | None = None
    duo_game_points: int | None = None

    @field_validator("solo_game_points", "duo_game_points", mode="before")
    @classmethod
    def _game_points_ints_only(cls, value, info):
        return _game_points_int_or_none(value, info.field_name)
    winner_side: int = Field(..., ge=1, le=2)  # 1 = solo, 2 = duo
    photon_room_id: str | None = Field(None, max_length=64)
    game_version: str | None = Field(None, max_length=32)
    region: str | None = Field(None, max_length=8)
    match_duration: int | None = Field(None, ge=0)
    _length = _length_or_not_known("1v2")
    started_at: datetime | None = None
    hmac_signature: str | None = Field(None, max_length=128)
    is_ranked: bool = False  # unscored at launch
    reported_by_steam_id: str = Field(..., max_length=20)
    solo_fps: int | None = Field(None, ge=0, le=10000)
    duo_a_fps: int | None = Field(None, ge=0, le=10000)
    duo_b_fps: int | None = Field(None, ge=0, le=10000)
    # Aug 7 — per-seat cumulative damage-dealt CSVs, matching the columns
    # migration 201 adds to ovt_matches. 1v2 has no telemetry table, so these
    # hang off the match row beside the fps averages rather than mirroring the
    # 2v2 per-slot blob. Advisory: outside the frozen 10-field HMAC canonical.
    # None from clients that predate them; NULL is "not recorded", never a real
    # zero (#257).
    solo_damage_timeline: str | None = Field(None, max_length=1024)
    duo_a_damage_timeline: str | None = Field(None, max_length=1024)
    duo_b_damage_timeline: str | None = Field(None, max_length=1024)
    # SR-CEIL: the rule for a sample (sample_stream_over_ceiling).
    check_sample_ceiling = field_validator(*OVT_SAMPLE_FIELDS, mode="before")(_sample_stream_ceiling)
    null_over_bound = model_validator(mode="before")(null_scalars_over_bound)   # SR-CEIL: scalars
    # Stage 2 (V3 S5): the advisory game id of a flagged room's report and
    # its separate signature over "game-id:{G}:{reporter}:{room}", outside
    # the frozen ten-field canonical. None from every other report.
    game_id: str | None = Field(None, max_length=64)
    game_id_sig: str | None = Field(None, max_length=128)
    # Ask 9 (migration 403): per-seat telemetry blobs like the 2v2 report's
    # (fps/ping/hit/block/damage timelines, counters, kills, deaths), stored
    # in ovt_match_telemetry. None from clients that predate them. Advisory,
    # outside the frozen 10-field canonical; NotRecordedWhenInvalid on each.
    solo_telemetry: Annotated[TeamPlayerTelemetry | None, NotRecordedWhenInvalid] = None
    duo_a_telemetry: Annotated[TeamPlayerTelemetry | None, NotRecordedWhenInvalid] = None
    duo_b_telemetry: Annotated[TeamPlayerTelemetry | None, NotRecordedWhenInvalid] = None
    # Ask 9 (migration 403): the game's point events, the pair
    # matches.point_timeline / point_times carries for 1v1 ("1:0,1:1": the two
    # sides' totals after each point; the seconds of each); solo is the
    # left side. Advisory, outside the frozen canonical, under the 1v1 pair's
    # rule for a sample.
    point_timeline: str | None = Field(None, max_length=512)
    point_times: str | None = Field(None, max_length=512)
    check_points = field_validator(*POINT_SAMPLE_FIELDS, mode="before")(_sample_stream_ceiling)


class OvtMatchResponse(BaseModel):
    match_id: UUID
    series_id: UUID
    series_status: str          # "active" | "completed"
    series_score: str           # solo-duo, from the reporter's own side perspective
    winner_side: int
    message: str = "1v2 match recorded"
    # Bug #129: the REPORTER's own reward for this game, so the client has
    # something to show. 1v2 paid xp+gold from day one but no surface ever
    # rendered it, which is why it read as "1v2 doesn't provide XP/gold".
    # Mirrors FfaMatchResponse / MatchResponse. Zero on an idempotent replay —
    # a re-report pays nothing, so it must not claim to.
    xp_gained: int = 0
    gold_gained: int = 0
    xp_bonuses: list[str] = Field(default_factory=list)


class Ovt1v2LeaderboardEntry(BaseModel):
    rank: int
    steam_id: str
    display_name: str
    # Bug 342: seen within 3 minutes and not "appear offline" -- decided in
    # SQL from players.last_seen so the edge-routed standby answers it too
    # (the in-process presence map does not replicate).
    is_online: bool = False
    # Item d (Sept 6): not seen for LEADERBOARD_ACTIVE_DAYS days, decided in
    # SQL from players.last_seen (any API contact; is_online reads the heartbeat-only presence_seen_at). Such rows are only
    # returned when the board is fetched with include_inactive=true.
    inactive: bool = False
    games_played: int
    wins: int
    losses: int
    win_rate: float
    solo_games: int
    duo_games: int
    # July 22: W/L split by role — games played as solo vs as duo half.
    solo_wins: int = 0
    solo_losses: int = 0
    duo_wins: int = 0
    duo_losses: int = 0
    level: int = 0
    title: str | None = None
    title_color: str | None = None
    last_played: str | None = None


class Ovt1v2LeaderboardResponse(BaseModel):
    entries: list[Ovt1v2LeaderboardEntry]
    total_players: int
    last_updated: datetime
    is_ranked: bool = False  # tells the client to show "unranked" labeling


class TeamStatsResponse(BaseModel):
    """Per-player 2v2 stats. Surfaced on the My Stats tab beside the 1v1 figures."""
    steam_id: str
    display_name: str
    rating: float
    rating_deviation: float
    peak_rating: float
    completed_series: int
    series_wins: int
    series_losses: int
    series_win_rate: float
    match_wins: int    # individual game wins inside completed/active series
    match_losses: int
    current_streak: int  # +N for win streak, -N for loss streak (counts series, not games)


class TeamMatchHistoryEntry(BaseModel):
    # Room rules (migration 306) — see MatchHistoryEntry.rules.
    rules: dict | None = None
    match_id: UUID
    series_id: str
    ended_at: datetime
    won: bool
    my_team: int
    t1a_steam_id: str
    t1a_name: str
    t1b_steam_id: str
    t1b_name: str
    t2a_steam_id: str
    t2a_name: str
    t2b_steam_id: str
    t2b_name: str
    t1_rounds_won: int
    t2_rounds_won: int
    t1_points_total: int = 0
    t2_points_total: int = 0
    cards_by_player: dict[str, list[CardPick]] = Field(default_factory=dict)  # keyed by steam_id
    series_score: str | None = None
    series_rating_change: float | None = None
    fps_by_player: dict[str, int] = Field(default_factory=dict)  # keyed by steam_id, 0 = missing


# ── FFA (free-for-all, 3-10 players) ─────────────────────────────────
class FfaPlayerEntry(KeptReport):
    """One participant in an FFA match report. Rounds/points are that player's
    own tallies from the mod's FFA score engine; cards/telemetry mirror the
    2v2 per-slot surface so stat parity holds from day one."""
    KEPT_BEFORE: ClassVar[frozenset] = frozenset((
        "steam_id display_name slot rounds_won points_total kills damage_dealt kill_timeline "
        "damage_dealt_timeline left_early absent game_points_at_leave fps cards card_offers telemetry "
        "end_stats").split())
    steam_id: str = Field(..., max_length=20)
    display_name: str = Field("Player", max_length=64)
    slot: int = Field(0, ge=0, le=15)
    rounds_won: int = Field(0, ge=0, le=FFA_ROUNDS_WON_MAX)
    points_total: int = Field(0, ge=0, le=200)
    # Placement tie-break (rounds, then points, then kills) — but ONLY when
    # the report verified under the v2 canonical, which SIGNS kills, AND the
    # lobby's frozen kills_tiebreak capability flag is set (see main.py
    # _verify_ffa_hmac + submit_ffa_match). 0 from pre-kills clients.
    # 2000 is deliberate SATURATION, part of the ordering RULE, not a bound
    # believed to exceed the ceiling (full-wipe battles advance no point, so
    # raw kills are structurally unbounded — Codex Aug-3 r2 find 3): the
    # client compares AND signs min(kills, 2000), so above the bound kills
    # compare equal on every surface by definition.
    kills: int = Field(0, ge=0, le=2000)
    # Damage dealt + cumulative kill/damage timelines (bugs #127 / #130).
    # Also OUTSIDE the frozen ffa: HMAC canonical (#213) — advisory telemetry,
    # bounded so a crafted value can't overflow a column and 500 the submit.
    # None (not 0) is the default ON PURPOSE: it is the ONLY way to tell a
    # pre-v1.35.3 client that never sends the field from a player who genuinely
    # dealt no damage. A `0` default would make both arrive as 0, and either the
    # avg-damage aggregate counts phantom zeros or it discards real ones (#257).
    # SR-CEIL: le is the C# int maximum, what the mod can send
    # (Math.Max(0, damageDealt)), the same range as one damage sample.
    damage_dealt: int | None = Field(None, ge=0, le=SAMPLE_VALUE_MAX)
    kill_timeline: str | None = Field(None, max_length=512)
    damage_dealt_timeline: str | None = Field(None, max_length=1024)
    # SR-CEIL: the rule for a sample (sample_stream_over_ceiling).
    check_sample_ceiling = field_validator(*FFA_SAMPLE_FIELDS, mode="before")(_sample_stream_ceiling)
    null_over_bound = model_validator(mode="before")(null_scalars_over_bound)   # SR-CEIL: scalars
    left_early: bool = False
    # True = left in an EARLIER game of the sitting (roster ghost: holds the
    # slot for the frozen-roster check, never rated/rewarded). False +
    # left_early = left DURING this game — still rated, so leaving at zero
    # score can't dodge the loss.
    absent: bool = False
    # Total half points the WHOLE FIELD had scored when this seat left,
    # set only on left_early entries by a client still in the room. A field
    # total below two full points, measured against the helper-derived
    # half-point threshold, leaves the seat unrated for this game.
    # None = not reported: a present player or a carried roster ghost. On a
    # left_early entry that is not absent it is REQUIRED: submit_ffa_match
    # refuses the report with 422 as its first statement
    # (backend/tests/test_ffa_leave_figure_required.py).
    # Also OUTSIDE the frozen ffa:
    # HMAC canonical, like absent and damage_dealt; submit_ffa_match refutes
    # contradictions in the signed points and rounds. Bounded so a crafted
    # value cannot overflow the SMALLINT column.
    # On an entry that did not leave, a value that does not fit is dropped
    # (null_unused_leave_figure) instead of refusing the report.
    game_points_at_leave: int | None = Field(None, ge=0, le=32000)
    drop_unused_leave_figure = model_validator(mode="before")(null_unused_leave_figure)
    fps: int | None = Field(None, ge=0, le=10000)
    # Generous hard bounds (reject only absurd bodies — the quarantine path
    # persists full payloads, so unbounded lists are a storage-inflation
    # primitive; Codex v1.36 find 6/9). The honest structural max at 10
    # players / first-to-10 is ~90 picks and ~450 offers; the award loops
    # truncate at 128/512.
    cards: list[CardPick] = Field(default_factory=list, max_length=256)
    # Per-draw offered candidates (§10 of the config-lobby spec: FFA reported
    # no offers at all, so every candidate-count question was answered from
    # 1v1-extrapolated data — this is the pre/post baseline). Outside the
    # frozen ffa: HMAC canonical; absent from pre-v1.36 clients. Only the
    # REPORTER can know every seat's offers under the same-card rule; in
    # private-roll games each client only knows its own, so entries here are
    # best-effort and bounded.
    card_offers: list[CardOfferEntry] = Field(default_factory=list, max_length=1024)
    # The entry's inline blob: NotRecordedWhenInvalid, as every seat blob.
    telemetry: Annotated[TeamPlayerTelemetry | None, NotRecordedWhenInvalid] = None
    # End-of-game build stats (migration 216) — see PlayerMatchData.end_stats
    # for the format. FFA does not use PlayerMatchData, so the field is
    # declared here too. Outside the frozen "ffa:"-tagged HMAC canonical.
    end_stats: str | None = Field(None, max_length=END_STATS_MAX_LEN)


class FfaMatchReport(KeptReport):
    """
    Submitted by the lowest-Steam-ID participant after an FFA game ends.
    HMAC canonical — variable-length format, domain-separated by the "ffa"
    literal so it can never collide with the frozen 7/10/11-field formats:
      ffa:{lobby_id}:{room}:{reporter}:{is_ranked}:{winner_steam}:{n}
        then, per player sorted by numeric steam id:
          v2 (v1.36.0+): :{steam}:{rounds}:{points}:{kills}
          v1 (legacy):   :{steam}:{rounds}:{points}
    The server accepts BOTH for one release (main.py _verify_ffa_hmac); the
    kills tie-break applies only to v2-verified reports.
    """
    KEPT_BEFORE: ClassVar[frozenset] = frozenset((
        "lobby_id players winner_steam_id photon_room_id game_version region match_duration started_at "
        "hmac_signature is_ranked reported_by_steam_id timeline self_lag").split())
    _as_sent: tuple | None = PrivateAttr(None)   # main._report_as_sent; in no dump
    lobby_id: str
    players: list[FfaPlayerEntry] = Field(..., min_length=2, max_length=FFA_PLAYERS_MAX)
    winner_steam_id: str = Field(..., max_length=20)
    photon_room_id: str | None = Field(None, max_length=64)
    game_version: str | None = Field(None, max_length=32)
    region: str | None = Field(None, max_length=8)
    match_duration: int | None = Field(None, ge=0)
    _length = _length_or_not_known("ffa")
    started_at: datetime | None = None
    hmac_signature: str | None = Field(None, max_length=160)
    is_ranked: bool = True
    reported_by_steam_id: str = Field(..., max_length=20)
    # Compact half-point event list "slot[R][G],slot,..." from the reporter's
    # engine (score-progression hover graph). Outside the frozen HMAC
    # canonical; absent from pre-timeline clients.
    timeline: str | None = Field(None, max_length=2000)
    # SR-CEIL: the FFA token rule (ffa_score_events); a failing timeline is NULL.
    check_timeline_rule = field_validator("timeline", mode="before")(_ffa_timeline_rule)
    # FFA readmission (V3 P3): 1 when the reporting seat holds a local lag
    # record for this game. Outside the HMAC canonical and advisory: it can
    # only move its own report behind the continuous reports of the game.
    self_lag: int = Field(0, ge=0, le=1)
    null_over_bound = model_validator(mode="before")(null_scalars_over_bound)   # SR-CEIL: scalars


def report_as_stored(obj):
    """A decoded report payload as its request model stores it today: the
    identity two copies of one report are compared by. A held row keeps the
    report as the models of ITS day parsed it, and the body as received is
    not on file, so the received form cannot be compared for a row held
    before a change of these rules; both copies are read through today's
    model instead, which gives one value whenever they came from one body.
    Every rule of the model is applied (streams, scalars, pairs, the leave
    figure), so a rule added later needs no second copy here. The model is
    named by the payload's own keys. A payload it does not take (a row the
    deletion scrub rewrote, or no report at all) keeps every value except
    the failing streams."""
    if isinstance(obj, dict):
        for key, model in (("players", FfaMatchReport), ("t1a", TeamMatchReport),
                           ("solo", OvtMatchReport), ("player1", MatchReport)):
            if key in obj:
                try:
                    return model.model_validate(obj).model_dump(mode="json")
                except ValidationError:
                    break
    return sample_ceiling_applied(obj)


def _fields_only(ann):
    """An annotation with every report model in it replaced by its fields_only_model."""
    if isinstance(ann, type) and issubclass(ann, BaseModel):
        return fields_only_model(ann)
    args = typing.get_args(ann)
    if not args or not any(isinstance(a, type) and issubclass(a, BaseModel) for a in args):
        return ann
    args = tuple(_fields_only(a) for a in args)
    if typing.get_origin(ann) in (typing.Union, types.UnionType):
        return typing.Union[args]
    return typing.get_origin(ann)[args]


def _bare_field(info):
    """A copy of a FieldInfo without NotRecordedWhenInvalid: its bounds stay."""
    info = copy.copy(info)
    info.metadata = [m for m in info.metadata if getattr(m, "func", None) is not _not_recorded_when_invalid]
    return info


@functools.lru_cache(maxsize=None)
def fields_only_model(cls):
    """A model with the fields and bounds of `cls`, nested models included,
    and none of their validators, NotRecordedWhenInvalid (a validator that
    stands in the field's own declaration) among them."""
    return create_model(cls.__name__ + "Fields", __config__=dict(cls.model_config) or None,
                        **{n: (_fields_only(f.annotation), _bare_field(f)) for n, f in cls.model_fields.items()})


def held_report_strict(cls, text):
    """A held report's JSON text, its types checked strictly field by field,
    then read as its own model `cls` (so the intake rules apply to what is
    returned). The check runs on fields_only_model: a mode="before"
    validator on the model hands pydantic Python values, for which strict
    mode refuses a time sent as a string, and the intake rules turn a wrong
    type into None before strict mode can see it."""
    fields_only_model(cls).model_validate_json(text, strict=True)
    return cls.model_validate_json(text)


class FfaMatchResponse(BaseModel):
    match_id: UUID
    lobby_id: UUID
    placement: int              # the REPORTER's own placement (1 = won)
    player_count: int
    rating_changes: dict[str, float] = Field(default_factory=dict)  # steam_id -> delta
    xp_gained: int = 0          # reporter's own
    gold_gained: int = 0        # reporter's own
    message: str = "FFA match recorded"
    # ── The lobby's authoritative progress (RJ-3 round 4) ─────────────────
    # Every answer given once the lobby row has been LOCKED carries these,
    # acceptances and refusals alike (a refusal carries them in its error body
    # — see main.py's FfaReportRefusal). An answer raised before there is a
    # lobby row to read carries none; among those are the 422 for an entry
    # that left during the game without its game_points_at_leave, the 403 for
    # an invalid signature, the integrity 400s (malformed roster, missing room
    # id) and the 404s (unknown player, lobby not found).
    # A consumer reads them when they
    # are present rather than assuming they always are.
    #
    # They exist because the game number a report names comes from the seats'
    # own physical game counter, published by the host and frozen once per
    # game: one terminally refused report leaves that number ahead of the
    # server for the rest of the sitting, and every later game is then refused
    # too. A client resynchronises from these instead — the consumer is
    # specified by RJ-CLIENT-RESYNC-CONTRACT.md in the rejoin lane's review
    # bundle, which is not a file in this repository, and no shipped client
    # reads these fields yet.
    #   games_played  — settled games of this sitting, INCLUDING this one when
    #                   this answer settled it.
    #   expected_game — the number the lobby's NEXT report has to name; always
    #                   games_played + 1.
    #   settled_game  — set only when the report NAMED a number and the lobby
    #                   already holds a row for that same number: which number
    #                   that is. A consumer drops such an outbox entry as
    #                   terminal instead of retrying it, which is why an answer
    #                   to a report that named no number never carries it.
    # Additive: a client that reads none of them behaves exactly as before.
    games_played: int = 0
    expected_game: int = 0
    settled_game: int | None = None


class FfaLeaderboardEntry(BaseModel):
    rank: int
    steam_id: str
    display_name: str
    # Bug 342: seen within 3 minutes and not "appear offline" -- decided in
    # SQL from players.last_seen so the edge-routed standby answers it too
    # (the in-process presence map does not replicate).
    is_online: bool = False
    # Item d (Sept 6): not seen for LEADERBOARD_ACTIVE_DAYS days, decided in
    # SQL from players.last_seen (any API contact; is_online reads the heartbeat-only presence_seen_at). Such rows are only
    # returned when the board is fetched with include_inactive=true.
    inactive: bool = False
    rating: int
    rd: int
    # Aug 12 item 2: glicko_ratings_ffa.peak_rating has been maintained on
    # every rated game since FFA shipped but was returned by no endpoint.
    # Defaults to the entry's current rating server-side when the stored peak
    # is NULL, so it is never lower than what the row already shows.
    peak_rating: int = 0
    games_played: int
    wins: int                   # 1st places
    top3: int
    avg_placement: float        # over recorded games
    win_rate: float             # fraction 0-1 (matches 1v1/2v2 convention)
    level: int = 0
    title: str | None = None
    title_color: str | None = None
    ffa_gold_earned: int = 0
    ffa_xp_earned: int = 0


class FfaLeaderboardResponse(BaseModel):
    entries: list[FfaLeaderboardEntry]
    total_players: int
    last_updated: datetime
    is_ranked: bool = True


# ── Compare-tab stat boards (Aug 6 item 1) ────────────────────────────
# All of these use PARALLEL ARRAYS instead of nested objects on purpose:
# the client parses flat arrays natively and JsonUtility silently fails on
# nested arrays (learning #25).

class RecordsBoardResponse(BaseModel):
    """Mini-leaderboard of per-game records (match-derived, Aug 17). Still
    parallel arrays (#25). The original three arrays keep their exact
    meaning so pre-Aug-17 clients parse unchanged; everything below them is
    additive enrichment: the game's date, the holder's resolved title +
    rating, their cards that game ('|'-joined), and the opponent. cards2 /
    ratings2 are populated only by the match-scoped game-length boards
    (both participants shown)."""
    board: str
    display_names: list[str] = Field(default_factory=list)
    steam_ids: list[str] = Field(default_factory=list)
    values: list[int] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)
    titles: list[str] = Field(default_factory=list)
    title_colors: list[str] = Field(default_factory=list)
    ratings: list[int] = Field(default_factory=list)
    cards: list[str] = Field(default_factory=list)
    names2: list[str] = Field(default_factory=list)
    steam_ids2: list[str] = Field(default_factory=list)
    cards2: list[str] = Field(default_factory=list)
    ratings2: list[int] = Field(default_factory=list)
    # Aug 18: the source match per row, so the admin record-removal control
    # can name exactly which (board, match, seat) to exclude.
    match_ids: list[str] = Field(default_factory=list)
    # Aug 18 (Sid: "show game duration, score"): per-row game details.
    # scores are preformatted holder-first with the half-point convention
    # (mirrors the client's FmtHalfScore residue rule — see _rec_half_score).
    durations: list[int] = Field(default_factory=list)
    scores: list[str] = Field(default_factory=list)


class CardTopPickersResponse(BaseModel):
    """Who picks one card the most, with their win rate holding it."""
    card_name: str
    display_names: list[str] = Field(default_factory=list)
    steam_ids: list[str] = Field(default_factory=list)
    picks: list[int] = Field(default_factory=list)
    win_rates: list[float] = Field(default_factory=list)  # 0..1 per entry


class CardPickersSummaryResponse(BaseModel):
    """Top pickers for EVERY card, flattened as 'card|name|picks|winrate'
    pipe-CSV strings (the client parses pipe strings natively; pipes are
    stripped from display names before assembly — names are adversarial
    input, #156)."""
    entries: list[str] = Field(default_factory=list)


class CardLeadersSummaryResponse(BaseModel):
    """Per-card top players by 5-0 sweeps and by match wins, flattened as
    'card|name|count' pipe-CSV strings (same #25/#156 rationale as
    CardPickersSummaryResponse). Rows arrive grouped by card in rank order."""
    sweepers: list[str] = Field(default_factory=list)
    winners: list[str] = Field(default_factory=list)


class RankedFriendsResponse(BaseModel):
    """Most-played ranked opponents (completed series count), pie source."""
    display_names: list[str] = Field(default_factory=list)
    steam_ids: list[str] = Field(default_factory=list)
    series_counts: list[int] = Field(default_factory=list)


class GoldSourcesResponse(BaseModel):
    """Where a player's positive gold came from, bucketed. Only buckets
    with a nonzero total appear; sorted by amount desc."""
    buckets: list[str] = Field(default_factory=list)
    amounts: list[int] = Field(default_factory=list)


class NemesisResponse(BaseModel):
    """Opponents with the best win rate against a set of target players."""
    display_names: list[str] = Field(default_factory=list)
    steam_ids: list[str] = Field(default_factory=list)
    wins: list[int] = Field(default_factory=list)
    games: list[int] = Field(default_factory=list)
    win_rates: list[float] = Field(default_factory=list)  # 0..1 per entry
    # Aug 7 — which of the REQUESTED targets actually faced this opponent,
    # index-aligned with the arrays above (element i is entry i's subset).
    # Nested rather than a comma-joined string because the entries are numeric
    # steam ids only: no user-authored text can appear inside, so the client may
    # slice this with a plain depth counter (the string-aware matcher of #156 is
    # only required where display names can carry brackets).
    faced_by: list[list[str]] = Field(default_factory=list)


class PlayerNemesisEntry(BaseModel):
    """One opponent on a single player's personal nemesis list. Counts are
    ranked 1v1 SERIES, not individual games."""
    steam_id: str
    display_name: str
    series_played: int
    series_lost: int
    loss_rate: float  # 0..1 — series_lost / series_played


class PlayerNemesisPlayer(BaseModel):
    """One of the requested players, with their own nemeses attached."""
    steam_id: str
    display_name: str
    nemeses: list[PlayerNemesisEntry] = Field(default_factory=list)


class PlayerNemesisResponse(BaseModel):
    """Per-player nemesis lists (Aug 7). NESTED, unlike the parallel-array
    boards above: the answer is grouped BY player, and flattening it would need
    a second index array for the client to regroup from. The client parses it by
    hand either way — JsonUtility silently fails on nested arrays (#25) — and
    display_name is user-authored, so that slicing must use the string-aware
    bracket matcher (#156).

    Semantic difference from NemesisResponse worth stating where it is easy to
    miss: co-selected targets are deliberately NOT excluded here. "Who beats me
    most" is a per-player question, and dropping a rival because they happen to
    also be selected would answer a different one."""
    players: list[PlayerNemesisPlayer] = Field(default_factory=list)


class BuildTypeResponse(BaseModel):
    """Ranked card picks classified into build-type buckets (weighted:
    a card touching N buckets adds 1 to each). Display-only taxonomy."""
    buckets: list[str] = Field(default_factory=list)
    counts: list[int] = Field(default_factory=list)
    total_picks: int = 0


class SimilarPlayersResponse(BaseModel):
    """Most similar players by profile vector (hit%, block%, ranked DPS,
    keys/sec, build-type shares). Scores are 0-100 display values."""
    display_names: list[str] = Field(default_factory=list)
    steam_ids: list[str] = Field(default_factory=list)
    similarity_scores: list[float] = Field(default_factory=list)


# ── Spectator mode (Aug 6 item 13, design §6) ─────────────────────────────

class SpectateAttestBody(BaseModel):
    """Fighter-side room attestation. Strict-session; POST body so the room
    credential never reaches access-log URLs (design §6.3)."""
    steam_id: str = Field(min_length=1, max_length=32)
    mode: str = Field(min_length=3, max_length=8)
    source_ref: str = Field(default="", max_length=64)
    room_name: str = Field(min_length=1, max_length=64)
    region: str = Field(default="", max_length=16)
    actor_number: int = Field(default=-1, ge=-1, le=255)
    fighter_target: int = Field(ge=2, le=10)
    room_capacity: int = Field(default=0, ge=0, le=32)
    spectator_protocol: int = Field(default=1, ge=1, le=100)
    phase: str = Field(default="", max_length=16)
    # Sorted comma-joined fighter steam ids — must be byte-identical across
    # all attesters (design §6.3).
    roster: str = Field(default="", max_length=400)


class SpectateCloseBody(BaseModel):
    """Fighter-side 'I have left this room'. Strict-session, and the caller
    must be in the room's roster — a stranger cannot close someone's game.

    Retracting your OWN attestation is always truthful, so this can only ever
    remove the caller from the live set; the row itself is ended only once no
    OTHER fighter is still attesting. That keeps an FFA leaver (whose exit does
    not end the game, #222) from closing a match the survivors are still
    playing, while a 1v1 pair walking away ends theirs immediately."""
    steam_id: str = Field(min_length=1, max_length=32)
    room_name: str = Field(min_length=1, max_length=64)


class SpectateGrantBody(BaseModel):
    steam_id: str = Field(min_length=1, max_length=32)
    game_id: str = Field(min_length=1, max_length=64)
    client_protocol: int = Field(default=1, ge=1, le=100)


class SpectateLeaseBody(BaseModel):
    """Heartbeat / leave — identifies the lease by id; identity comes from
    the strict session, never the body."""
    steam_id: str = Field(min_length=1, max_length=32)
    lease_id: str = Field(min_length=1, max_length=64)


class SpectateValidateEntry(BaseModel):
    actor_number: int = Field(ge=0, le=255)
    steam_id: str = Field(default="", max_length=32)


class SpectateValidateBody(BaseModel):
    """Master-fighter validation of claimed spectator actors (design §6.6)."""
    steam_id: str = Field(min_length=1, max_length=32)
    room_name: str = Field(min_length=1, max_length=64)
    spectators: list[SpectateValidateEntry] = Field(default_factory=list, max_length=8)
    # Session report round 5 MEDIUM 1: the participant tuple the master read
    # from its own room when it took this spectator inventory - the room's
    # mode and its fighters' steam ids, sorted and comma-joined exactly as
    # its attest sends them. Round 6 MEDIUM 1: beside them, the room row's
    # game id and server-derived source, as the server answered the master's
    # last participant attest of that same mode and roster. The route grants
    # a watch only when all of them are the live room row's under the room
    # lock, and records these values (main._SPECTATE_GRANT_OBSERVED_TUPLE).
    # Round 7 MEDIUM 1: and the room row's generation from that same attest
    # answer (migration 364: it only increases, and advances on every change
    # of any other value here). All five absent is the request shape of every
    # released client (1.40.3 and earlier): it is answered as before, and
    # writes no grant. Some without the others is refused (422), including
    # round 6's four without the generation.
    observed_game_id: str | None = Field(default=None, max_length=64)
    observed_generation: int | None = Field(default=None, ge=1, le=9223372036854775807)
    observed_mode: str | None = Field(default=None, min_length=3, max_length=8)
    observed_source_ref: str | None = Field(default=None, max_length=64)
    observed_roster: str | None = Field(default=None, max_length=400)


class AllowSpectatorsBody(BaseModel):
    steam_id: str = Field(min_length=1, max_length=32)
    allow: bool
