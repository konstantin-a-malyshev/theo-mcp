"""Form rules for the results of classifying reception passages.

The classification itself lives in the theo-research repository
(`classifications/reception-passages.md`) and changes often: dimensions and
values come and go. The server does not know it and does not try to: it trusts
the analyst who sends a `receptionPassageAnalysis` to have applied the version
named in `classificationVersion`, and checks only the *form* of what arrives —
dimension ids look like dimension ids, values like value ids, failure markers
like failure markers. A new dimension or value therefore needs no change here.

Every dimension is stored as its own vertex property, named after the dimension
id: `R.wording` -> `rWording`, `C.opponent-identified-by` ->
`cOpponentIdentifiedBy`. The mapping is reversible, which is how a stored
analysis is read back into `{dimension id: values}` without a list of
dimensions. The value is a string; several items are joined with `"; "` in the
order given, because the first value is the main one and a multi-valued
property would lose that order.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

NOT_APPLICABLE = "n/a"
VALUE_SEPARATOR = "; "

# `R.level-origen`: side R or C, then kebab-case parts that each start with a
# letter — that is what keeps `rLevelOrigen` -> `R.level-origen` unambiguous.
_DIMENSION_ID = re.compile(r"(?P<side>[RC])\.(?P<name>[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)*)")
# `rLevelOrigen`: lower-case side, then capitalised parts. The capital in second
# position sets dimension properties apart from every other field of an analysis.
_DIMENSION_PROPERTY = re.compile(r"[rc](?:[A-Z][a-z0-9]*)+")
_VALUE_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_VERSION = re.compile(r"\d+\.\d+(?:\.\d+)?")


def dimension_property_name(dimension_id: str) -> str:
    """`R.level-origen` -> `rLevelOrigen`."""
    match = _DIMENSION_ID.fullmatch(dimension_id)
    if not match:
        raise ValueError(
            f"Invalid dimension id {dimension_id!r}: expected R.<name> or C.<name>, "
            "the name in kebab-case, e.g. 'R.wording', 'C.opponent-identified-by'"
        )
    parts = match["name"].split("-")
    return match["side"].lower() + "".join(p[:1].upper() + p[1:] for p in parts)


def is_dimension_property(name: str) -> bool:
    return bool(_DIMENSION_PROPERTY.fullmatch(name))


def dimension_id_of_property(name: str) -> str:
    """`rLevelOrigen` -> `R.level-origen`."""
    if not is_dimension_property(name):
        raise ValueError(f"{name!r} is not a dimension property")
    parts = re.findall(r"[A-Z][a-z0-9]*", name[1:])
    return f"{name[0].upper()}." + "-".join(p.lower() for p in parts)


def resolve_dimension_id(key: str) -> str:
    """A dimension id from its id (`R.wording`) or its property name (`rWording`)."""
    if is_dimension_property(key):
        return dimension_id_of_property(key)
    dimension_property_name(key)  # raises on a malformed id
    return key


def dimension_sort_key(dimension_id: str) -> tuple[int, str]:
    """R before C, then alphabetical: a stable order without the classification."""
    return (0 if dimension_id.startswith("R.") else 1, dimension_id)


# --- analyst, time, version ----------------------------------------------------

# `human:<name>` or
# `ai:<agent>; model=<model id>[; skill=<skill name>@<skill version>][; effort=<level>]
# [; skillDate=<date of the skill version>]`.
ANALYST_FORMAT = (
    "human:<name>  or  ai:<agent>; model=<model id>[; skill=<skill name>@<skill version>]"
    "[; effort=<level>][; skillDate=<YYYY-MM-DD>], "
    "e.g. 'human:Jane Doe' or "
    "'ai:claude-code; model=claude-opus-5-5; skill=refine-reception-classification@795ca95'"
)
_HUMAN = re.compile(r"human:(?P<name>[^;:\s][^;]*)")
_AI = re.compile(
    r"ai:(?P<agent>[A-Za-z0-9._-]+)"
    r"; model=(?P<model>[A-Za-z0-9._:/-]+)"
    r"(?:; skill=(?P<skill>[A-Za-z0-9._-]+)@(?P<skill_version>[A-Za-z0-9._+-]+))?"
    r"(?:; effort=(?P<effort>[a-z]+))?"
    r"(?:; skillDate=(?P<skill_date>\d{4}-\d{2}-\d{2}))?"
)


def normalize_analyst(analyst: str) -> str:
    """Check the analyst against `ANALYST_FORMAT`; collapse stray whitespace."""
    text = re.sub(r"\s*;\s*", "; ", str(analyst).strip())
    text = re.sub(r"\s+", " ", text)
    human = _HUMAN.fullmatch(text)
    if human:
        return f"human:{human['name'].strip()}"
    if _AI.fullmatch(text):
        return text
    raise ValueError(f"Invalid analyst {analyst!r}. Expected: {ANALYST_FORMAT}")


def normalize_classification_version(version: str) -> str:
    text = str(version).strip()
    if not _VERSION.fullmatch(text):
        raise ValueError(f"Invalid classificationVersion {version!r}: expected e.g. '0.4'")
    return text


def normalize_moment(value: str | None, field: str) -> str:
    """ISO 8601 with a time zone -> UTC `YYYY-MM-DDTHH:MM:SSZ`; None -> now.

    The stored form sorts lexicographically in time order. A time without a zone
    is refused: it would silently mean the server's zone.
    """
    if value is None or str(value).strip() == "":
        moment = datetime.now(timezone.utc)
    else:
        text = str(value).strip()
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
        except ValueError:
            raise ValueError(
                f"Invalid {field} {value!r}: expected ISO 8601, e.g. '2026-12-03T14:05:00Z'"
            ) from None
        if moment.tzinfo is None:
            raise ValueError(
                f"{field} {value!r} has no time zone: add 'Z' for UTC or an offset like '+03:00'"
            )
    return moment.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- cost of an analysis ------------------------------------------------------


def _non_negative_number(value: Any, field: str) -> float | None:
    """A finite number >= 0, given as a number or a string; None or "" -> None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        number = math.nan if isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        number = math.nan
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{field} must be a number >= 0, got {value!r}")
    return number


# Tokens are recorded by kind, because each kind is priced differently: the
# fields follow the `usage` of the Anthropic API (input_tokens,
# cache_creation.ephemeral_5m_input_tokens / ephemeral_1h_input_tokens,
# cache_read_input_tokens, output_tokens).
TOKEN_FIELDS = (
    "tokensInput",          # input read without the cache
    "tokensCacheWrite5m",   # input written to the cache with a 5-minute lifetime
    "tokensCacheWrite1h",   # input written to the cache with a 1-hour lifetime
    "tokensCacheRead",      # input read from the cache
    "tokensOutput",         # output, thinking included
)


def normalize_token_count(value: Any, field: str) -> int | None:
    number = _non_negative_number(value, field)
    if number is None:
        return None
    if not number.is_integer():
        raise ValueError(f"{field} must be a whole number, got {value!r}")
    return int(number)


def normalize_duration_seconds(value: Any) -> float | None:
    return _non_negative_number(value, "durationSeconds")


# The price of those tokens in US dollars, as the agent's client works it out from
# its own price list (Claude Code: `total_cost_usd`). It depends on that list, so
# the token counts stay the primary record; this is a convenience next to them.
def normalize_cost_usd(value: Any) -> float | None:
    return _non_negative_number(value, "costUsd")


# --- passage markup ------------------------------------------------------------
#
# The translation of an analysis covers the context as well, so the passage is
# marked off: "… ▶ the passage ◀ …". The signs are meant for a human reader, and
# unlike brackets they are not among the editorial signs of text editions.
PASSAGE_OPEN = "▶"
PASSAGE_CLOSE = "◀"


def check_passage_markup(text: str, field: str) -> None:
    """Require exactly one non-empty `▶ … ◀` in the text."""
    if text.count(PASSAGE_OPEN) == 1 and text.count(PASSAGE_CLOSE) == 1:
        inner = text.partition(PASSAGE_OPEN)[2]
        if PASSAGE_CLOSE in inner and inner.partition(PASSAGE_CLOSE)[0].strip():
            return
    raise ValueError(
        f"{field} must mark the passage with exactly one {PASSAGE_OPEN}…{PASSAGE_CLOSE} "
        "pair around its text"
    )


# --- failure markers -------------------------------------------------------------
#
# Any dimension may record that the analyst could not apply it, instead of (or
# next to) the values. A marker starts with `!`, so it can never be mistaken for
# a value id.
NO_FIT = "!no-fit"  # the dimension applies, but no value of its list fits
UNDECIDED = "!undecided"  # two or more values compete: `!undecided[proof|premise]`
ILL_POSED = "!ill-posed"  # the question or its definitions do not work for this passage
INSUFFICIENT_TEXT = "!insufficient-text"  # the available text does not allow a decision

FAILURE_MARKERS: dict[str, str] = {
    NO_FIT: "the dimension applies, but the classification lacks a value that fits",
    UNDECIDED + "[a|b]": "the analyst could not choose between the values listed in brackets",
    ILL_POSED: "the question or the definitions of the dimension do not work for this passage",
    INSUFFICIENT_TEXT: "the text at hand (cut context, unlocated or damaged passage) does not allow a decision",
}
_UNDECIDED = re.compile(r"!undecided\[(?P<candidates>[^\]]*)\]")
_SIMPLE_MARKERS = {NO_FIT, ILL_POSED, INSUFFICIENT_TEXT}


def is_failure_marker(value: str) -> bool:
    return value.startswith("!")


def _split_values(raw: Any) -> list[str]:
    """Split on `;` and `,`, but not inside the brackets of `!undecided[...]`."""
    if isinstance(raw, (list, tuple)):
        items = [str(v) for v in raw]
    else:
        items = re.split(r"[;,](?![^\[]*\])", str(raw))
    return [v.strip() for v in items if v.strip()]


def _check_value_ids(dimension_id: str, values: list[str]) -> None:
    for v in values:
        if not _VALUE_ID.fullmatch(v):
            raise ValueError(
                f"{dimension_id}: {v!r} is not a value id (kebab-case), '{NOT_APPLICABLE}' "
                f"or a failure marker ({', '.join(FAILURE_MARKERS)})"
            )


def _normalize_marker(dimension_id: str, marker: str) -> str:
    text = re.sub(r"\s+", "", marker)
    if text in _SIMPLE_MARKERS:
        return text
    undecided = _UNDECIDED.fullmatch(text)
    if not undecided:
        raise ValueError(
            f"{dimension_id}: unknown failure marker {marker!r}. Allowed: {', '.join(FAILURE_MARKERS)}"
        )
    candidates = [c for c in re.split(r"[|,]", undecided["candidates"]) if c]
    if len(candidates) < 2:
        raise ValueError(f"{dimension_id}: {UNDECIDED} needs at least two candidate values, got {marker!r}")
    if len(set(candidates)) != len(candidates):
        raise ValueError(f"{dimension_id}: repeated candidate in {marker!r}")
    _check_value_ids(dimension_id, candidates)
    return f"{UNDECIDED}[{'|'.join(candidates)}]"


def normalize_dimension_value(dimension_id: str, raw: Any) -> str | None:
    """One dimension's items -> the stored string, or None to clear it.

    Items are value ids, `n/a` (alone), or failure markers, at most one of each
    kind, e.g. `exegesis; !undecided[polemic|doctrinal]`. Only the form is
    checked: whether the values exist in the classification, and whether the
    dimension takes one value or several, is the analyst's responsibility.
    """
    if raw is None:
        return None
    items = _split_values(raw)
    if not items:
        return None

    if NOT_APPLICABLE in items:
        if len(items) > 1:
            raise ValueError(f"{dimension_id}: '{NOT_APPLICABLE}' cannot be combined with other items")
        return NOT_APPLICABLE

    values = [v for v in items if not is_failure_marker(v)]
    markers = [_normalize_marker(dimension_id, m) for m in items if is_failure_marker(m)]

    if len(set(values)) != len(values):
        raise ValueError(f"{dimension_id}: repeated value in {values}")
    kinds = [m.split("[", 1)[0] for m in markers]
    if len(set(kinds)) != len(kinds):
        raise ValueError(f"{dimension_id}: repeated failure marker in {markers}")
    _check_value_ids(dimension_id, values)

    for m in markers:
        if m.startswith(UNDECIDED):
            overlap = set(m[len(UNDECIDED) + 1:-1].split("|")) & set(values)
            if overlap:
                raise ValueError(
                    f"{dimension_id}: {sorted(overlap)} both assigned and listed as undecided"
                )
    return VALUE_SEPARATOR.join(values + markers)


def normalize_classification(classification: dict[str, Any]) -> dict[str, str | None]:
    """`{dimension id or property: items}` -> `{property: stored string or None}`."""
    out: dict[str, str | None] = {}
    for key, raw in classification.items():
        dimension_id = resolve_dimension_id(key)
        prop = dimension_property_name(dimension_id)
        if prop in out:
            raise ValueError(f"{dimension_id} is given twice")
        out[prop] = normalize_dimension_value(dimension_id, raw)
    return out


def normalize_dimension_list(raw: Any, field: str) -> str | None:
    """A list of dimension ids (`strainedDimensions`) -> stored string."""
    if raw is None:
        return None
    ids = [resolve_dimension_id(v) for v in _split_values(raw)]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{field}: repeated dimension in {ids}")
    return VALUE_SEPARATOR.join(ids) or None


def _items(stored: Any) -> list[str]:
    return [v.strip() for v in str(stored).split(";") if v.strip()]


def failed_dimensions(props: dict[str, Any]) -> str | None:
    """The dimensions of stored properties that carry a failure marker, as stored string."""
    ids = sorted(
        (
            dimension_id_of_property(k)
            for k, v in props.items()
            if is_dimension_property(k) and v and any(is_failure_marker(i) for i in _items(v))
        ),
        key=dimension_sort_key,
    )
    return VALUE_SEPARATOR.join(ids) or None


def classification_view(props: dict[str, Any]) -> dict[str, list[str]]:
    """Stored dimension properties -> `{dimension id: [items]}`, R before C.

    Every dimension reads back as a list, whatever its cardinality: the server
    does not know the cardinality, and one shape is easier to consume. Empty
    dimensions are left out.
    """
    view = {
        dimension_id_of_property(k): _items(v)
        for k, v in props.items()
        if is_dimension_property(k) and v not in (None, "")
    }
    return {k: view[k] for k in sorted(view, key=dimension_sort_key)}
