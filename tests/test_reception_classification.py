import re

import pytest

from theo_mcp_server import reception_classification as rc
from theo_mcp_server.schema import REQUIRED_PROPS
from theo_mcp_server.validation import (
    normalize_edge_label,
    normalize_label,
    validate_and_fix_properties,
)


@pytest.mark.parametrize(
    "dimension_id, prop",
    [
        ("R.wording", "rWording"),
        ("R.level-origen", "rLevelOrigen"),
        ("C.opponent-identified-by", "cOpponentIdentifiedBy"),
        ("C.level2-x", "cLevel2X"),
    ],
)
def test_property_names_round_trip(dimension_id, prop):
    assert rc.dimension_property_name(dimension_id) == prop
    assert rc.dimension_id_of_property(prop) == dimension_id
    assert rc.resolve_dimension_id(prop) == dimension_id
    assert rc.resolve_dimension_id(dimension_id) == dimension_id


@pytest.mark.parametrize(
    "bad", ["wording", "X.wording", "R.Wording", "R.word_ing", "R.-wording", "R.2nd", "R."]
)
def test_malformed_dimension_ids(bad):
    with pytest.raises(ValueError):
        rc.dimension_property_name(bad)


def test_dimension_properties_are_told_from_other_fields():
    for name in ("rWording", "cOpponentIdentifiedBy"):
        assert rc.is_dimension_property(name)
    for name in (
        "caption", "contextPurpose", "contextRejectedAnswer", "referencePurpose",
        "classificationVersion", "createdAt", "analyst", "analystNotes",
    ):
        assert not rc.is_dimension_property(name)


def test_schema_accepts_any_dimension_property():
    assert normalize_label("receptionpassageanalysis") == "receptionPassageAnalysis"
    assert normalize_edge_label("analyzes") == "analyzes"
    assert REQUIRED_PROPS["receptionPassageAnalysis"] == {
        "caption", "analyst", "classificationVersion"
    }
    props = validate_and_fix_properties(
        "receptionPassageAnalysis", {"rBrandNewDimension": "x", "analystNotes": "n"}, False
    )
    assert props["rBrandNewDimension"] == "x"
    with pytest.raises(ValueError):
        validate_and_fix_properties("receptionPassageAnalysis", {"note": "n"}, False)


def test_normalize_classification():
    out = rc.normalize_classification(
        {
            "R.wording": "verbatim",
            "R.function": ["exegesis-object", "defended"],
            "cPurpose": "exegesis; polemic",
            "C.worship-type": "n/a",
            "C.emotion": None,
            "C.not-yet-in-any-version": "whatever-value",
        }
    )
    assert out == {
        "rWording": "verbatim",
        "rFunction": "exegesis-object; defended",
        "cPurpose": "exegesis; polemic",
        "cWorshipType": "n/a",
        "cEmotion": None,
        "cNotYetInAnyVersion": "whatever-value",
    }


@pytest.mark.parametrize(
    "classification",
    [
        {"R.function": ["proof", "proof"]},  # repeated
        {"R.function": ["proof", "n/a"]},  # n/a combined
        {"R.wording": "Verbatim"},  # not kebab-case
        {"R.wording": "word for word"},
        {"wording": "verbatim"},  # not a dimension id
        {"R.wording": "verbatim", "rWording": "adapted"},  # given twice
    ],
)
def test_normalize_classification_rejects(classification):
    with pytest.raises(ValueError):
        rc.normalize_classification(classification)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("!no-fit", "!no-fit"),
        ("!undecided[ verbatim | adapted ]", "!undecided[verbatim|adapted]"),
        (["!undecided[verbatim, adapted]"], "!undecided[verbatim|adapted]"),
        ("exegesis; !undecided[polemic, doctrinal]", "exegesis; !undecided[polemic|doctrinal]"),
        (["exegesis", "!no-fit", "!ill-posed"], "exegesis; !no-fit; !ill-posed"),
        ("!insufficient-text", "!insufficient-text"),
    ],
)
def test_failure_markers(raw, expected):
    assert rc.normalize_dimension_value("C.purpose", raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "!gave-up",  # unknown marker
        "!undecided[verbatim]",  # one candidate
        "!undecided[verbatim|Word]",  # malformed candidate
        "exegesis; !undecided[exegesis|polemic]",  # assigned and undecided
        "!no-fit; !no-fit",  # repeated marker
        "n/a; !no-fit",  # n/a stands alone
    ],
)
def test_failure_markers_rejected(raw):
    with pytest.raises(ValueError):
        rc.normalize_dimension_value("C.purpose", raw)


def test_failed_dimensions():
    stored = {
        "rWording": "!ill-posed",
        "cPurpose": "exegesis; !no-fit",
        "cTone": "neutral",
        "rFunction": "proof",
        "caption": "has ! in it",
    }
    assert rc.failed_dimensions(stored) == "R.wording; C.purpose"
    assert rc.failed_dimensions({"rWording": "verbatim"}) is None


def test_classification_view():
    stored = {
        "cPurpose": "exegesis; !no-fit",
        "rWording": "recast",
        "cWorshipType": "n/a",
        "rFunction": "naming; proof",
        "caption": "x",
        "contextPurpose": "y",
    }
    view = rc.classification_view(stored)
    assert view == {
        "R.function": ["naming", "proof"],
        "R.wording": ["recast"],
        "C.purpose": ["exegesis", "!no-fit"],
        "C.worship-type": ["n/a"],
    }
    assert list(view) == ["R.function", "R.wording", "C.purpose", "C.worship-type"]


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("human:Jane Doe", "human:Jane Doe"),
        ("  human:  Jane Doe ", None),  # space after the colon is refused
        (
            "ai:claude-code;model=claude-opus-5-5;  skill=refine-reception-classification@795ca95",
            "ai:claude-code; model=claude-opus-5-5; skill=refine-reception-classification@795ca95",
        ),
        ("ai:claude-code; model=claude-opus-5-5", "ai:claude-code; model=claude-opus-5-5"),
        (
            "ai:claude-code; model=claude-opus-5-5; skill=refine-reception-classification@795ca95+dirty",
            "ai:claude-code; model=claude-opus-5-5; skill=refine-reception-classification@795ca95+dirty",
        ),
        (
            "ai:claude-code; model=claude-sonnet-5-5; skill=analyze-reception-passage@795ca95; effort=low",
            "ai:claude-code; model=claude-sonnet-5-5; skill=analyze-reception-passage@795ca95; effort=low",
        ),
        ("ai:claude-code; model=claude-opus-5-5; effort=", None),
        ("Claude", None),
        ("ai:claude-code", None),
        (
            "ai:claude-code; model=claude-sonnet-5-5; skill=analyze-reception-passage@795ca95; effort=low; skillDate=2026-12-01",
            "ai:claude-code; model=claude-sonnet-5-5; skill=analyze-reception-passage@795ca95; effort=low; skillDate=2026-12-01",
        ),
        ("ai:claude-code; model=m; skill=x@1; skillDate=yesterday", None),
        ("ai:claude-code; skill=x@1", None),
        ("human:", None),
    ],
)
def test_normalize_analyst(raw, expected):
    if expected is None:
        with pytest.raises(ValueError):
            rc.normalize_analyst(raw)
    else:
        assert rc.normalize_analyst(raw) == expected


def test_normalize_moment():
    assert rc.normalize_moment("2026-12-03T14:05:00Z", "reviewedAt") == "2026-12-03T14:05:00Z"
    assert rc.normalize_moment("2026-12-03T17:05:00.123+03:00", "reviewedAt") == "2026-12-03T14:05:00Z"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", rc.normalize_moment(None, "reviewedAt"))
    with pytest.raises(ValueError):
        rc.normalize_moment("2026-12-03T14:05:00", "reviewedAt")  # no time zone
    with pytest.raises(ValueError):
        rc.normalize_moment("yesterday", "reviewedAt")


def test_normalize_classification_version():
    assert rc.normalize_classification_version(" 0.4 ") == "0.4"
    with pytest.raises(ValueError):
        rc.normalize_classification_version("v0.4")


def test_cost_fields():
    assert rc.normalize_token_count("1200", "tokensOutput") == 1200
    assert rc.normalize_token_count(0, "tokensCacheRead") == 0
    assert rc.normalize_duration_seconds("1.1") == 1.1
    assert isinstance(rc.normalize_duration_seconds(2), float)
    assert rc.normalize_token_count("", "tokensInput") is None
    assert rc.normalize_duration_seconds(None) is None
    assert rc.normalize_cost_usd("1.4361") == 1.4361
    assert rc.normalize_cost_usd(None) is None
    props = validate_and_fix_properties(
        "receptionPassageAnalysis",
        {"tokensCacheRead": "5", "tokensCacheWrite1h": 7, "durationSeconds": 3, "costUsd": "2"},
        False,
    )
    assert props == {"tokensCacheRead": 5, "tokensCacheWrite1h": 7, "durationSeconds": 3.0,
                     "costUsd": 2.0}


@pytest.mark.parametrize(
    "normalize, bad",
    [
        (lambda v: rc.normalize_token_count(v, "tokensOutput"), 1.5),
        (lambda v: rc.normalize_token_count(v, "tokensOutput"), -1),
        (lambda v: rc.normalize_token_count(v, "tokensOutput"), True),
        (rc.normalize_duration_seconds, -0.1),
        (rc.normalize_duration_seconds, "nan"),
        (rc.normalize_duration_seconds, "a minute"),
        (rc.normalize_cost_usd, -0.01),
        (rc.normalize_cost_usd, "$1.44"),
    ],
)
def test_cost_fields_rejected(normalize, bad):
    with pytest.raises(ValueError):
        normalize(bad)


def test_passage_markup():
    rc.check_passage_markup("Before. ▶ He said (Jn 8:21). ◀ After.", "translationEn")
    rc.check_passage_markup("▶\nonly the passage\n◀", "translationEn")


@pytest.mark.parametrize(
    "bad",
    [
        "no tags at all",
        "▶ never closed",
        "◀ reversed ▶",
        "▶ ◀",
        "▶ one ◀ ▶ two ◀",
    ],
)
def test_passage_markup_rejected(bad):
    with pytest.raises(ValueError):
        rc.check_passage_markup(bad, "translationEn")


def test_normalize_dimension_list():
    assert rc.normalize_dimension_list(["R.function", "cArgument"], "x") == "R.function; C.argument"
    assert rc.normalize_dimension_list("", "x") is None
    with pytest.raises(ValueError):
        rc.normalize_dimension_list(["function"], "x")
