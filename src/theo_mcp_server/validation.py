from __future__ import annotations

import json
from typing import Any

from .schema import (
    ALLOWED_EDGE_LABELS,
    ALLOWED_PROPS,
    LABELS_CANON,
    LOCUS_LEVELS,
    RECEPTION_PASSAGE_ENUMS,
    REQUIRED_PROPS,
)
from .reception_classification import is_dimension_property, normalize_analyst
from .corrections import refuse_correction_props

# Properties stored as integers, per label.
INT_PROPS: dict[str, tuple[str, ...]] = {
    "verse": ("chapter", "importIndex", "verse"),
    "quotation": ("importIndex",),
    "receptionWork": ("dateNotBefore", "dateNotAfter"),
    "receptionPassage": ("pageStart", "pageEnd", "lineStart", "lineEnd"),
    "receptionPassageAnalysis": (
        "tokensInput", "tokensCacheWrite5m", "tokensCacheWrite1h", "tokensCacheRead",
        "tokensOutput",
    ),
    "receptionPassageAnalysisRun": (
        "passagesSelected", "passagesStored", "passagesSkipped", "passagesFailed",
        "tokensInput", "tokensCacheWrite5m", "tokensCacheWrite1h", "tokensCacheRead",
        "tokensOutput",
    ),
    "interpretationBuildRun": (
        "meaningsSelected", "meaningsPlaced", "meaningsWithdrawn", "callsMade",
        "interpretationsCreated", "interpretationsExtended", "personsCreated",
        "tokensInput", "tokensCacheWrite5m", "tokensCacheWrite1h", "tokensCacheRead",
        "tokensOutput",
    ),
    "notionBuildRun": (
        "interpretationsSelected", "interpretationsLinked", "interpretationsWithoutNotion",
        "notionsCreated", "notionsLinked", "notionsMerged", "notionsSplit", "notionsRewritten",
        "notionsDeleted", "groupsCreated", "groupsDeleted", "referencesAdded", "referencesRemoved",
        "callsMade",
        "tokensInput", "tokensCacheWrite5m", "tokensCacheWrite1h", "tokensCacheRead",
        "tokensOutput",
    ),
}

# Properties stored as floating-point numbers, per label.
FLOAT_PROPS: dict[str, tuple[str, ...]] = {
    "receptionPassageAnalysis": ("durationSeconds", "costUsd"),
    "receptionPassageAnalysisRun": ("durationSeconds", "costUsd"),
    "interpretationBuildRun": ("durationSeconds", "costUsd"),
    "notionBuildRun": ("durationSeconds", "costUsd"),
}

# Properties stored as booleans, per label.
BOOL_PROPS: dict[str, tuple[str, ...]] = {
    "receptionWork": ("fragmentary",),
}

_TRUE = {"true", "1", "yes"}
_FALSE = {"false", "0", "no"}


def _coerce_bool(key: str, value: Any) -> bool:
    """Parse a boolean property. Strings are explicit: bool('False') is True."""
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(f"Property '{key}' must be a boolean, got {value!r}")


def _coerce_corpus_locator(value: Any) -> str:
    """A receptionWork's corpusLocator, stored as compact JSON on one line.

    Its format belongs to theo-research (`docs/corpus-locator.md`) and is checked
    there; the server only makes sure it is a JSON object. A dict is accepted too,
    so a caller need not escape JSON by hand.
    """
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Property 'corpusLocator' must be a JSON object: {exc}") from None
    else:
        parsed = value
    if not isinstance(parsed, dict) or not parsed:
        raise ValueError(f"Property 'corpusLocator' must be a non-empty JSON object, got {value!r}")
    return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))


def _check_locus_levels(value: Any) -> str:
    """Which biblIndex levels locusStart/locusEnd hold, dotted, in biblIndex order."""
    parts = str(value).strip().split(".")
    if len(set(parts)) != len(parts) or [lvl for lvl in LOCUS_LEVELS if lvl in parts] != parts:
        raise ValueError(
            f"Property 'locusLevels' must be some of {'.'.join(LOCUS_LEVELS)}, dotted, "
            f"in that order; got {value!r}"
        )
    return ".".join(parts)


def normalize_label(label: str) -> str:
    key = label if label in LABELS_CANON else label.lower()
    if key not in LABELS_CANON:
        raise ValueError(f"Unknown label '{label}'. Allowed: {sorted(set(LABELS_CANON.values()))}")
    return LABELS_CANON[key]


def normalize_edge_label(edge_label: str) -> str:
    if edge_label not in ALLOWED_EDGE_LABELS:
        # try case-insensitive match
        for e in ALLOWED_EDGE_LABELS:
            if e.lower() == edge_label.lower():
                return e
        raise ValueError(f"Unknown edge label '{edge_label}'. Allowed: {sorted(ALLOWED_EDGE_LABELS)}")
    return edge_label


def validate_and_fix_properties(label: str, props: dict[str, Any], require_required: bool = True) -> dict[str, Any]:
    allowed = ALLOWED_PROPS[label]
    required = REQUIRED_PROPS[label]
    refuse_correction_props(props)

    unknown = set(props.keys()) - allowed
    if label == "receptionPassageAnalysis":
        # one property per classification dimension, whatever the classification has
        unknown = {k for k in unknown if not is_dimension_property(k)}
    if unknown:
        raise ValueError(f"Unknown properties for label '{label}': {sorted(unknown)}. Allowed: {sorted(allowed)}")

    if require_required:
        missing = required - set(props.keys())
        if missing:
            raise ValueError(f"Missing required properties for '{label}': {sorted(missing)}")

    out: dict[str, Any] = dict(props)

    # Coerce ints where expected
    for k in INT_PROPS.get(label, ()):
        if k in out and out[k] is not None:
            out[k] = int(out[k])

    for k in FLOAT_PROPS.get(label, ()):
        if k in out and out[k] is not None:
            out[k] = float(out[k])

    for k in BOOL_PROPS.get(label, ()):
        if k in out and out[k] is not None:
            out[k] = _coerce_bool(k, out[k])

    # who wrote the vertex's text, format as in the analyses
    if label in ("notion", "interpretation") and out.get("analyst") is not None:
        out["analyst"] = normalize_analyst(out["analyst"])

    if label == "receptionWork" and out.get("corpusLocator") not in (None, ""):
        out["corpusLocator"] = _coerce_corpus_locator(out["corpusLocator"])

    if label == "receptionPassage" and out.get("locusLevels") not in (None, ""):
        out["locusLevels"] = _check_locus_levels(out["locusLevels"])

    if label == "receptionPassage":
        for k, allowed_values in RECEPTION_PASSAGE_ENUMS.items():
            value = out.get(k)
            if value is not None and value != "" and value not in allowed_values:
                raise ValueError(
                    f"Invalid {k}: {value!r}. Must be one of: {', '.join(sorted(allowed_values))}"
                )

    return out
