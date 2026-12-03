"""The hand-made author short-name table and the passage caption built from it.

No graph needed: `import_biblindex` is imported as a module.
"""

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import import_biblindex as ib  # noqa: E402

from theo_mcp_server.validation import validate_and_fix_properties  # noqa: E402


def _rows() -> list[dict[str, str]]:
    with open(ib.SHORT_NAMES_PATH, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_table_is_complete_and_short():
    rows = _rows()
    ids = [row["id"] for row in rows]
    assert len(ids) == len(set(ids))
    for row in rows:
        short = row["shortName"]
        assert short and short == short.strip(), row
        assert len(short) <= 26, row  # the whole point of the column


def test_attribution_markers_are_kept_apart():
    by_name = {row["name"]: row["shortName"] for row in _rows()}
    assert by_name["Athanasius of Alexandria"] == "Athanasius"
    assert by_name["Athanasius of Alexandria (Ps.-)"] == "Ps.-Athanasius"
    assert by_name["Athanasius of Alexandria (?)"] == "Athanasius (?)"


def test_passage_caption_starts_with_author():
    row = {
        "pos_start_book": "OS", "pos_start_chapter": "1", "pos_start_paragraph": "4",
        "pos_start_page": "86", "pos_start_subpage": "", "pos_start_line": "25",
        "reference": "Jn 8:21", "quotation_id": "1608701",
    }
    assert (
        ib.passage_caption(row, "SERM.", "Isaac of Stella")
        == "Isaac of Stella [SERM.] OS.1.4 p.86 l.25 — Jn 8:21 (bi:1608701)"
    )
    assert ib.passage_caption(row, "SERM.") == "[SERM.] OS.1.4 p.86 l.25 — Jn 8:21 (bi:1608701)"


def test_author_prefix_joins_several_authors():
    names = {"1": "Gregory of Agrigentum", "2": "Metrophanes of Smyrna"}
    assert ib.author_prefix(["1", "2"], names) == "Gregory of Agrigentum & Metrophanes of Smyrna"
    assert ib.author_prefix(["1", "3"], names) == "Gregory of Agrigentum"


def test_correction_tables_are_consistent():
    extra = {row["id"]: row for row in ib.read_csv(str(ib.EXTRA_AUTHORS_PATH))}
    assert all(not i.isdigit() and row["shortName"] for i, row in extra.items())
    for work_id, ids in ib.read_work_authors().items():
        assert work_id.isdigit()
        assert ids and all(i.isdigit() or i in extra for i in ids), work_id


def test_override_replaces_the_work_authors():
    authors = {"325": {"name": "Dionysius the Areopagite (?)"},
               "dubia": {"name": "Dionysius of Alexandria (?)"}}
    work = {"id": "8967", "authors_ids": "325", "author_names": "Dionysius the Areopagite (?)"}
    assert ib.work_author_ids(work, authors) == ["325"]
    assert ib.work_author_ids(work, authors, {"8967": ["dubia"]}) == ["dubia"]
    assert ib.work_author_names(work, authors, {"8967": ["dubia"]}) == "Dionysius of Alexandria (?)"
    assert ib.work_author_names(work, authors) == "Dionysius the Areopagite (?)"


def test_manual_person_has_its_own_key():
    author = {"id": "dionysius-alexandrinus-dubia", "name": "Dionysius of Alexandria (?)",
              "latinName": "", "abbreviation": "", "iri": "", "_source": ib.MANUAL_SOURCE}
    props = validate_and_fix_properties("person", ib.person_props(author, "Dionysius of Alex. (?)"))
    assert props["sourceKey"] == "manual:dionysius-alexandrinus-dubia"
    assert props["source"] == "manual"
    assert "sourceId" not in props and "sourceUrl" not in props


def test_person_props_pass_validation():
    author = {
        "id": "28", "name": "Cyril of Alexandria", "latinName": "Cyrillus Alexandrinus",
        "abbreviation": "CYR-ALE", "iri": "/api/authors/28", "_source": ib.SOURCE,
    }
    props = validate_and_fix_properties("person", ib.person_props(author, "Cyril of Alexandria"))
    assert props["sourceKey"] == "biblindex:28"
    assert props["shortName"] == "Cyril of Alexandria"
    assert props["sourceUrl"] == "https://www.biblindex.org/api/authors/28"
