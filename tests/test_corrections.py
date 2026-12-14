import pytest

from theo_mcp_server import corrections as c
from theo_mcp_server.validation import validate_and_fix_properties


def test_actor():
    assert c.check_actor(" user:konstantin ") == "user:konstantin"
    assert c.check_actor("script:build_notions.py@notionBuildRun 2026-12-14") == \
        "script:build_notions.py@notionBuildRun 2026-12-14"
    for bad in ("", "konstantin", "robot:x", "user:", "user:a\nb", "user:a · b", None):
        with pytest.raises(ValueError):
            c.check_actor(bad)


def test_description():
    assert c.check_description("  one\ntwo  ") == "one\ntwo"
    for bad in ("", "   ", "## heading", "one\n## two", "one\n\ntwo", None):
        with pytest.raises(ValueError):
            c.check_description(bad)


def test_parse_correction():
    assert c.parse_correction(None) is None
    got = c.parse_correction({"by": "user:k", "description": "fixed"})
    assert got == c.Correction("user:k", "fixed")
    with pytest.raises(ValueError):
        c.parse_correction({"by": "user:k", "description": "x", "fields": ["a"]})
    with pytest.raises(ValueError):
        c.parse_correction({"by": "user:k"})


def test_edge_lines():
    assert c.edge_line("-", "isSupportedBy", "A") == '- isSupportedBy "A"'
    assert c.edge_line("+", "supports", "B", "why") == '+ supports "B" · reason: "why"'
    assert c.edge_line("~", "isSupportedBy", "C", "new", "old") == \
        '~ isSupportedBy "C" · reason: "old" → "new"'
    assert c.edge_line("~", "isSupportedBy", "C", "new", "") == \
        '~ isSupportedBy "C" · reason: — → "new"'


def test_created_props():
    props = c.created_props("notion", "user:k")
    assert props["createdBy"] == "user:k" and props["correctionCount"] == 0
    assert props["createdAt"].endswith("Z")
    assert "createdBy" not in c.created_props("interpretation", None)
    assert c.created_props("verse", None) == {}
    with pytest.raises(ValueError):
        c.created_props("notionBuildRun", "script:x")


def test_journal_fields_refused_in_properties():
    for key in c.CORRECTION_PROPS:
        with pytest.raises(ValueError):
            validate_and_fix_properties("notion", {"caption": "x", key: "y"})


def test_append_entries():
    first = c.append_entry({}, ["description"], [], c.Correction("user:k", "Wrong claim."),
                           "2026-12-14T09:00:00Z")
    assert first == {
        "correctionLog": "## 2026-12-14T09:00:00Z · user:k · description\nWrong claim.",
        "correctionCount": 1,
        "correctedFields": "description",
        "correctedAt": "2026-12-14T09:00:00Z",
        "correctedBy": "user:k",
    }
    second = c.append_entry(first, ["edges:isSupportedBy", "description"], ['- isSupportedBy "A"'],
                            c.Correction("claude:m", "Wrong edge."), "2026-12-15T10:00:00Z")
    assert second["correctionCount"] == 2
    assert second["correctedFields"] == "description, edges:isSupportedBy"
    assert second["correctionLog"].startswith(first["correctionLog"] + "\n\n## 2026-12-15T10:00:00Z")
    entries = c.parse_log(second["correctionLog"])
    assert [e["by"] for e in entries] == ["user:k", "claude:m"]
    assert entries[1]["fields"] == ["edges:isSupportedBy", "description"]
    assert entries[1]["lines"] == ['- isSupportedBy "A"', "Wrong edge."]


def test_journal_collects_by_vertex():
    j = c.Journal(c.Correction("user:k", "x"))
    j.field(1, "quotation", "status")                      # service field
    j.field(1, "quotation", "text")
    j.field(2, "notionBuildRun", "comments")               # not correctable
    j.edge(3, "interpretation", "notionBuildRun", "-", "isAnalyzedBy", "run")  # service edge
    j.edge(3, "interpretation", "notion", "-", "supports", "N")
    j.edge(3, "interpretation", "notion", "+", "supports", "M")
    assert set(j.changes) == {1, 3}
    assert j.changes[1].fields == ["text"]
    assert j.changes[3].fields == ["edges:supports"]
    assert j.changes[3].lines == ['- supports "N"', '+ supports "M"']


def test_quote_journal():
    assert c.quote_journal("A", "") == ['Merged "A", which had no corrections.']
    lines = c.quote_journal("A", "## t · user:k · description\nfix")
    assert lines[1:] == ["> ## t · user:k · description", "> fix"]
    assert not any(line.startswith("## ") for line in lines)
