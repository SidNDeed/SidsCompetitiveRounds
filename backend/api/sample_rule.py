"""THE parse rule for stored telemetry streams (SR-CEIL). Standard library only,
so the api (through schemas) and the Discord bot (Dockerfile.bot copies this
file beside discord_bot.py) read every stream with the same code.

A telemetry stream is "v,v,...", "a:b,a:b,..." or "s:k:c,..." (the macro
windows); the block streams lead with the "v2|" dialect marker. The mod writes
every part as a C# int, so:
  - ONE leading "v2|" is not part of the stream, and it is stripped here and
    nowhere else. A stream from an older server that carries "v2|v2|" keeps
    its second marker in its first token, so it fails the rule (not recorded);
  - the stream is tokens joined by ","; every token has the field's number of
    ":" parts; every part is ASCII "-?[0-9]{1,10}" with a value in
    [SAMPLE_VALUE_MIN, SAMPLE_VALUE_MAX];
  - if ANY part fails, the WHOLE stream fails: stored as NULL, read and
    returned as absent. No good prefix is ever used. A stream with no samples
    (None, "", a bare "v2|") is not recorded either.
The FFA scoring timeline has its own token grammar under the same whole-stream
rule (ffa_score_events). The block-stream era is block_is_v2: only the "v2|"
dialect is activated:successful; a legacy stream's left value is damage taken.
The mod's copy of this rule is SessionReportRules.SampleRows / BlockIsV2.
"""
import re

SAMPLE_VALUE_MIN = -2_147_483_648
SAMPLE_VALUE_MAX = 2_147_483_647
SAMPLE_DIALECT = "v2|"
_SAMPLE_INT = re.compile(r"-?[0-9]{1,10}")
_FFA_TOKEN = re.compile(r"([0-9]{1,10})(R?)(G?)")


def sample_part(piece):
    """One part under the rule: its int value, or None when it fails."""
    if not isinstance(piece, str) or _SAMPLE_INT.fullmatch(piece) is None:
        return None
    v = int(piece)
    return v if SAMPLE_VALUE_MIN <= v <= SAMPLE_VALUE_MAX else None


def sample_tokens(csv):
    """The tokens of a stream after its ONE "v2|" marker (no filtering)."""
    if not csv or not isinstance(csv, str):
        return []
    if csv.startswith(SAMPLE_DIALECT):
        csv = csv[len(SAMPLE_DIALECT):]
    return csv.split(",") if csv else []


def sample_rows(csv):
    """The stream as a list of int tuples (one per token), [] for no stream
    (None, "" or a bare "v2|"), or None when the stream fails the rule."""
    if csv is None:
        return []
    if not isinstance(csv, str):
        return None
    rows, arity = [], None
    for tok in sample_tokens(csv):
        parts = tok.split(":")
        if arity is None:
            arity = len(parts)
        elif len(parts) != arity:
            return None
        vals = tuple(sample_part(p) for p in parts)
        if any(v is None for v in vals):
            return None
        rows.append(vals)
    return rows


def sample_arity(csv):
    """Parts per token of a stream that passes the rule (0 for no stream), or
    None when it fails."""
    rows = sample_rows(csv)
    if rows is None:
        return None
    return len(rows[0]) if rows else 0


def sample_field_arity(name):
    """Parts per token of a named stream field: the macro windows are
    "second:keys:clicks", the hit / block streams and the 1v1 point totals are
    pairs, every other stream is one value per token."""
    if "macro" in name:
        return 3
    if name.endswith(("hit_timeline", "block_timeline", "hit_tl", "block_tl")) or name == "point_timeline":
        return 2
    return 1


def sample_values(csv, arity):
    """The stream's rows when it passes the rule with exactly `arity` parts and
    has at least one sample; None otherwise (not recorded)."""
    rows = sample_rows(csv)
    if not rows or len(rows[0]) != arity:
        return None
    return rows


def block_is_v2(csv):
    """The one era rule for block streams: activated:successful only in the
    "v2|" dialect (and only when the stream passes the rule)."""
    return isinstance(csv, str) and csv.startswith(SAMPLE_DIALECT) and sample_values(csv, 2) is not None


def ffa_score_events(timeline):
    """The FFA scoring timeline ("slot[R][G]" tokens joined by ",", FfaMode's
    TimelineString) as [(slot, converted), ...]: every token must match the
    grammar WHOLE, the slot inside the 32-bit range; [] for no timeline; None
    when any token fails (the whole timeline is absent)."""
    if timeline is None or timeline == "":
        return []
    if not isinstance(timeline, str):
        return None
    out = []
    for tok in timeline.split(","):
        m = _FFA_TOKEN.fullmatch(tok)
        if m is None or int(m.group(1)) > SAMPLE_VALUE_MAX:
            return None
        out.append((int(m.group(1)), m.group(2) == "R"))
    return out
