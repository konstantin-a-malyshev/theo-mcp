"""Import the biblIndex export into the graph as receptionWorks and receptionPassages.

Reads the three CSV files produced by `biblindex-importer` and creates:

    receptionWork -contains-> receptionPassage -refersTo-> verse | verseGroup
    receptionWork -writtenBy-> person

Authors become `person` vertices whose `shortName` comes from the hand-made table
`scripts/data/biblindex-author-short-names.csv`; that short name prefixes every
passage caption. Once a person exists, its `shortName` in the graph wins over the
table, so a name corrected by hand survives re-runs. `--update-captions` rewrites
the captions of passages that are already in the graph to the current form —
after a `shortName` changed, or to bring old passages up to date.
`--update-locus-levels` likewise sets `locusLevels` on passages imported before
the property existed.

Missing `verseGroup` vertices are created, and every group the import links to is
itself linked to its verses (`verseGroup -contains-> verse`), including groups that
existed before — without those edges there is no way back from a verse to the
passages that quote it through a group. **Verses are never created** — they come
from the Bible import, so a reference to a verse that does not exist in the graph
is reported and left unlinked rather than invented. `corpusPath` and `ctsUrn` stay
empty: matching a work to the normalized corpus is a separate step.

Dry run by default; `--apply` writes.

    python scripts/import_biblindex.py --source-dir ../biblindex-importer/output
    python scripts/import_biblindex.py --work-id 7978 --apply          # one work first
    python scripts/import_biblindex.py --apply --log tmp/import.json   # everything
    python scripts/import_biblindex.py --update-captions --apply       # re-caption
    python scripts/import_biblindex.py --update-locus-levels --apply   # backfill locusLevels

Identity and re-runs: every vertex carries `sourceKey` (`biblindex:<id>`), which is
backed by the `bySourceKey` composite index. A re-run skips what is already there,
so an interrupted import can simply be started again. Each passage is created
together with its edges in one traversal, so a passage never ends up without them.

Field semantics are documented in `docs/reception-schema.md`.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

from gremlin_python.process.graph_traversal import GraphTraversalSource, __
from gremlin_python.process.traversal import P, T

from theo_mcp_server.gremlin_client import _is_closed_connection_error, get_g_for_tests
from theo_mcp_server.schema import LOCUS_LEVELS
from theo_mcp_server.corrections import created_props
from theo_mcp_server.validation import validate_and_fix_properties

SOURCE = "biblindex"
SOURCE_BASE_URL = "https://www.biblindex.org"
DEFAULT_SOURCE_DIR = "../biblindex-importer/output"
MANUAL_SOURCE = "manual"
# Work fields taken from its author — they change when the attribution is corrected.
AUTHOR_DERIVED_WORK_PROPS = ("caption", "tlgAuthorId", "dateNotBefore", "dateNotAfter")
DATA_DIR = Path(__file__).parent / "data"
SHORT_NAMES_PATH = DATA_DIR / "biblindex-author-short-names.csv"
EXTRA_AUTHORS_PATH = DATA_DIR / "extra-authors.csv"
WORK_AUTHORS_PATH = DATA_DIR / "biblindex-work-authors.csv"

# Batches are sized by *payload*, not by item count. Gremlin Server's default
# `maxContentLength` is 64 KB and it answers a bigger request by closing the
# connection, with no error that says why. Works run ~615 B each and passages
# ~730 B, so a hundred of either would sit right at the limit: 100 works measured
# 60 KB median and 100 KB worst case. The budget keeps a wide margin, because the
# estimate below is deliberately rough.
REQUEST_BUDGET_BYTES = 24_000
MAX_ITEMS_PER_REQUEST = 50
EDGE_STEP_WEIGHT = 120  # a V().as_().addE().from_().to() chain per edge
EDGE_BATCH_SIZE = 50

# `quotation_types` mixes several axes and 60% of its mass is undocumented
# typographic sigla (`<`, `>`, `]`, `/`). Only the labels whose meaning is plain
# are mapped; everything stays verbatim in `sourceTags`, so the rest can be
# derived later without re-importing. First match in this order wins.
REFERENCE_TYPE_TAGS = (
    ("lemma", "lemma"),
    ("quotation", "quotation"),
    ("paraphrase", "paraphrase"),
    ("allusion", "allusion"),
)
UNCERTAIN_TAGS = {"uncertainty", "one of the several references proposed"}
VERIFICATION_STATUSES = {"checked", "unchecked", "error"}


# --- reading the export ------------------------------------------------------


def read_csv(path: str) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def iter_quotations(path: str) -> Iterator[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        yield from csv.DictReader(fh)


def read_short_names(path: Path) -> dict[str, str]:
    """`{author id: shortName}` from a hand-made table with `id` and `shortName`."""
    return {row["id"]: row["shortName"].strip() for row in read_csv(str(path))
            if row["shortName"].strip()}


def read_authors(source_dir: str, extra_path: Path = EXTRA_AUTHORS_PATH) -> dict[str, dict[str, str]]:
    """biblIndex authors plus the hand-made ones, `{id: record}`.

    Every record carries `_source`: `biblindex` for the export's own, `manual` for
    the authors biblIndex lacks (`scripts/data/extra-authors.csv`). Their ids are
    words, never numbers, so the two cannot collide.
    """
    authors = {a["id"]: {**a, "_source": SOURCE}
               for a in read_csv(f"{source_dir}/biblindex-authors.csv")}
    for row in read_csv(str(extra_path)):
        if row["id"].isdigit():
            raise ValueError(f"extra author id must not be a number: {row['id']!r}")
        authors[row["id"]] = {
            "id": row["id"], "name": row["name"], "latinName": row["latinName"],
            "abbreviation": "", "iri": "", "tlgId": row["tlgId"],
            "birthDateStart": "", "deathDateStart": "", "deathDateEnd": "",
            "_source": MANUAL_SOURCE,
        }
    return authors


def read_work_authors(path: Path = WORK_AUTHORS_PATH) -> dict[str, list[str]]:
    """`{biblIndex work id: author ids}` — corrections of biblIndex's attribution."""
    return {row["work_id"]: [i.strip() for i in row["author_ids"].split(";") if i.strip()]
            for row in read_csv(str(path))}


def person_key(author: dict[str, str]) -> str:
    """`sourceKey` of an author's person: `biblindex:28`, `manual:<word id>`."""
    return f"{author['_source']}:{author['id']}"


def year_of(value: str) -> int | None:
    """Year out of a biblIndex date like `0370-01-01T12:44:49+00:09`."""
    head = (value or "").strip()[:4]
    return int(head) if head.isdigit() else None


# --- building vertex properties ----------------------------------------------


def work_author_ids(
    work: dict[str, str],
    authors: dict[str, dict[str, str]],
    overrides: dict[str, list[str]] | None = None,
) -> list[str]:
    """The work's author ids, in the source's order — or the corrected ones.

    An entry in `biblindex-work-authors.csv` replaces biblIndex's attribution.
    Ids unknown to `authors` are dropped either way.
    """
    if overrides and work["id"] in overrides:
        ids = overrides[work["id"]]
    else:
        ids = [i.strip() for i in work["authors_ids"].split(";")]
    return [i for i in ids if i in authors]


def work_author_names(
    work: dict[str, str],
    authors: dict[str, dict[str, str]],
    overrides: dict[str, list[str]] | None = None,
) -> str:
    """Author part of the work caption: biblIndex's own, unless corrected."""
    if overrides and work["id"] in overrides:
        return "; ".join(authors[i]["name"].strip()
                         for i in work_author_ids(work, authors, overrides))
    return work["author_names"]


def work_caption(work: dict[str, str], collisions: set[str], author_names: str | None = None) -> str:
    """`<author>. <latin title>`, with the source id appended when ambiguous.

    The suffix goes on *every* member of a colliding group rather than on the
    later ones, so the caption does not depend on iteration order.
    """
    title = work["latinName"] or work["name"]
    names = work["author_names"] if author_names is None else author_names
    caption = f"{names}. {title}".strip()
    return f"{caption} (bi:{work['id']})" if caption in collisions else caption


def person_props(author: dict[str, str], short_name: str) -> dict[str, Any]:
    props: dict[str, Any] = {
        "caption": author["name"].strip(),
        "shortName": short_name,
        "nameLatin": author["latinName"].strip(),
        "abbreviation": author["abbreviation"].strip(),
        "source": author["_source"],
        "sourceId": author["id"] if author["_source"] == SOURCE else "",
        "sourceKey": person_key(author),
        "sourceUrl": f"{SOURCE_BASE_URL}{author['iri']}" if author["iri"] else "",
    }
    return {k: v for k, v in props.items() if v != ""}


def author_prefix(author_ids: list[str], short_names: dict[str, str]) -> str:
    """Short names of the work's authors, `&`-joined (one work in the export has two)."""
    return " & ".join(short_names[i] for i in author_ids if short_names.get(i))


def work_props(
    work: dict[str, str],
    authors: dict[str, dict[str, str]],
    caption: str,
    overrides: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    own_authors = [authors[i] for i in work_author_ids(work, authors, overrides)]

    props: dict[str, Any] = {
        "caption": caption,
        "title": work["name"],
        "titleLatin": work["latinName"],
        "abbreviation": work["abbreviation"],
        "language": work["transmissionLanguages"],
        "clavis": work["clavisNumbers"],
        "note": work["description"],
        "source": SOURCE,
        "sourceId": work["id"],
        "sourceKey": f"{SOURCE}:{work['id']}",
        "sourceUrl": f"{SOURCE_BASE_URL}{work['iri']}" if work["iri"] else "",
    }
    if work["fragment"]:
        props["fragmentary"] = work["fragment"]

    # A single identified author gives two things: the TLG number that the corpus
    # matching will start from, and a defensible dating — the work cannot predate
    # its author's birth nor outlive their death.
    if len(own_authors) == 1:
        author = own_authors[0]
        tlg = author["tlgId"].strip()
        if tlg.isdigit():
            props["tlgAuthorId"] = f"tlg{int(tlg):04d}"
        born = year_of(author["birthDateStart"])
        died = year_of(author["deathDateEnd"]) or year_of(author["deathDateStart"])
        if born is not None:
            props["dateNotBefore"] = born
        if died is not None:
            props["dateNotAfter"] = died

    return {k: v for k, v in props.items() if v != "" and v is not None}


def locus(row: dict[str, str], side: str) -> str:
    """The logical path as a dotted string, e.g. `OS.1.4` — empty when absent."""
    parts = [row[f"pos_{side}_{level}"].strip() for level in LOCUS_LEVELS]
    return ".".join(part for part in parts if part)


def locus_levels(row: dict[str, str]) -> str:
    """Which levels `locus` joined, e.g. `chapter.paragraph` for `16.38` — empty when none.

    `locus` drops the empty levels, so without this `16.38` could as well be
    book.paragraph. The end of a locus has the levels of its start or none at all
    (checked on the whole export), so one value serves both.
    """
    return ".".join(level for level in LOCUS_LEVELS if row[f"pos_start_{level}"].strip())


def as_int(value: str) -> int | None:
    value = (value or "").strip()
    return int(value) if value.lstrip("-").isdigit() else None


def tags_of(row: dict[str, str]) -> list[str]:
    return [t.strip() for t in (row["quotation_types"] or "").split(";") if t.strip()]


def passage_caption(row: dict[str, str], work_abbrev: str, author: str = "") -> str:
    """`Cyril of Alexandria [IO.COM] 1.4 p.86 l.25 — Jn 8:21 (bi:1608701)`.

    `author` is the authors' short name (`author_prefix`). The source id is always
    part of it: captions have to be unique, and the same locus with the same
    reference does occur more than once in the export.
    """
    pieces = [author, f"[{work_abbrev}]" if work_abbrev else ""]
    pieces.append(locus(row, "start"))
    page, line = row["pos_start_page"].strip(), row["pos_start_line"].strip()
    subpage = row["pos_start_subpage"].strip()
    if page:
        pieces.append(f"p.{page}{subpage}")
    if line:
        pieces.append(f"l.{line}")
    head = " ".join(p for p in pieces if p)
    reference = row["reference"].strip()
    return f"{head} — {reference} (bi:{row['quotation_id']})".strip(" —")


def passage_props(
    row: dict[str, str], work: dict[str, str] | None, work_abbrev: str, author: str = ""
) -> dict[str, Any]:
    tags = tags_of(row)
    reference_type = next(
        (value for tag, value in REFERENCE_TYPE_TAGS if tag in tags), ""
    )
    status = row["verification_status"].strip()

    props: dict[str, Any] = {
        "caption": passage_caption(row, work_abbrev, author),
        "reference": row["reference"].strip(),
        "referenceSystem": row["bible"].strip(),
        "referenceType": reference_type,
        # Absence of an uncertainty marker is not a claim of certainty, so
        # `certain` is never asserted here.
        "certainty": "uncertain" if UNCERTAIN_TAGS & set(tags) else "",
        "verificationStatus": status if status in VERIFICATION_STATUSES else "",
        "sourceTags": "; ".join(tags),
        "edition": row["edition"].strip(),
        "editionName": row["edition_name"].strip(),
        "locusStart": locus(row, "start"),
        "locusEnd": locus(row, "end"),
        "locusLevels": locus_levels(row),
        "subpageStart": row["pos_start_subpage"].strip(),
        "subpageEnd": row["pos_end_subpage"].strip(),
        "citation": row["position"].strip(),
        "attributedTo": row["quoted_author"].strip(),
        "note": row["description"].strip(),
        "textOriginal": row["content"].strip(),
        "source": SOURCE,
        "sourceId": row["quotation_id"],
        "sourceKey": f"{SOURCE}:{row['quotation_id']}",
    }

    for name, column in (
        ("pageStart", "pos_start_page"),
        ("pageEnd", "pos_end_page"),
        ("lineStart", "pos_start_line"),
        ("lineEnd", "pos_end_line"),
    ):
        value = as_int(row[column])
        if value is not None:
            props[name] = value

    # The language of the quoted text is the work's, when the work has exactly one.
    if props["textOriginal"] and work and ";" not in work["transmissionLanguages"]:
        props["textLanguage"] = work["transmissionLanguages"].strip()

    return {k: v for k, v in props.items() if v != "" and v is not None}


# --- resolving the biblical target -------------------------------------------


def target_caption(row: dict[str, str]) -> tuple[str, str] | None:
    """`(kind, caption)` of the verse or verseGroup this passage refers to.

    Built from the structured `start_*`/`end_*` columns, not from `reference`:
    some references carry a stray space (`Jn 14: 23`) and would not match a
    caption. The shapes follow the verseGroup conventions of the graph tools.
    """
    book = row["start_book"].strip()
    start_chapter, start_verse = row["start_chapter"].strip(), row["start_verse"].strip()
    end_chapter, end_verse = row["end_chapter"].strip(), row["end_verse"].strip()
    kind = row["sequence_type"].strip()

    if not book:
        return None

    if kind == "verse" and start_chapter and start_verse:
        return "verse", f"{book} {start_chapter}:{start_verse}"

    if kind == "consecutive_verses" and start_chapter and start_verse and end_verse:
        if start_chapter == end_chapter:
            return "verseGroup", f"{book} {start_chapter}:{start_verse}-{end_verse}"
        return "verseGroup", f"{book} {start_chapter}:{start_verse}-{end_chapter}:{end_verse}"

    if kind == "chapter" and start_chapter:
        if start_chapter == end_chapter or not end_chapter:
            return "verseGroup", f"{book} {start_chapter}"
        return "verseGroup", f"{book} {start_chapter}-{end_chapter}"

    if kind == "book":
        return "verseGroup", book

    return None


def verse_sort_key(caption: str) -> tuple[int, int]:
    _, _, locus_part = caption.partition(" ")
    chapter, _, verse = locus_part.partition(":")
    return int(chapter), int(verse)


def group_members(caption: str, verses: list[str]) -> list[str]:
    """Verse captions covered by a verseGroup caption.

    `verses` must be the book's captions in canonical order. Every group gets its
    members, the whole-book one included: without `verseGroup -contains-> verse`
    there is no way back from a verse to the passages that quote it through a
    group, and a missing edge is invisible later while a present one can still be
    filtered out in a query.
    """
    book, _, locus_part = caption.partition(" ")
    in_book = [v for v in verses if v.startswith(f"{book} ")]
    if not locus_part:
        return in_book  # the whole book, e.g. `Jn`

    def bounds(part: str, default_verse: str | None) -> tuple[int, int] | None:
        chapter, _, verse = part.partition(":")
        if not chapter.isdigit():
            return None
        if verse.isdigit():
            return int(chapter), int(verse)
        if default_verse is None:
            return None
        return int(chapter), int(default_verse)

    if "-" in locus_part:
        left, _, right = locus_part.partition("-")
        start = bounds(left, "0")
        if ":" not in right:
            # `Jn 1-4` (whole chapters) or `Jn 1:3-4` (verses within the chapter)
            if ":" in left:
                chapter = left.partition(":")[0]
                right = f"{chapter}:{right}"
            else:
                right = f"{right}:9999"
        end = bounds(right, "9999")
        if not start or not end:
            return []
    else:
        start = bounds(locus_part, "0")
        end = bounds(locus_part, "9999") if ":" not in locus_part else start
        if not start or not end:
            return []

    return [v for v in in_book if start <= verse_sort_key(v) <= end]


# --- graph access ------------------------------------------------------------


def load_keyed_ids(g: GraphTraversalSource, type: str, key: str) -> dict[str, int]:
    """`{key property: internal id}` for every vertex of a type that carries it."""
    rows = (
        g.V().has("type", type).has(key)
        .project("k", "id").by(key).by(T.id)
        .toList()
    )
    return {row["k"]: int(row["id"]) for row in rows}


def load_passages(g: GraphTraversalSource) -> dict[str, tuple[int, str]]:
    """`{sourceKey: (internal id, caption)}` of the receptionPassages in the graph."""
    rows = (
        g.V().has("type", "receptionPassage").has("sourceKey")
        .project("k", "id", "caption")
        .by("sourceKey")
        .by(T.id)
        .by(__.coalesce(__.values("caption"), __.constant("")))
        .toList()
    )
    return {row["k"]: (int(row["id"]), row["caption"]) for row in rows}


def load_passage_locus_levels(g: GraphTraversalSource) -> dict[str, tuple[int, str]]:
    """`{sourceKey: (internal id, locusLevels or "")}` of the receptionPassages in the graph."""
    rows = (
        g.V().has("type", "receptionPassage").has("sourceKey")
        .project("k", "id", "levels")
        .by("sourceKey")
        .by(T.id)
        .by(__.coalesce(__.values("locusLevels"), __.constant("")))
        .toList()
    )
    return {row["k"]: (int(row["id"]), row["levels"]) for row in rows}


def load_person_short_names(g: GraphTraversalSource) -> dict[str, str]:
    """`{sourceKey: shortName}` of the persons in the graph that carry both."""
    rows = (
        g.V().has("type", "person").has("sourceKey").has("shortName")
        .project("k", "s").by("sourceKey").by("shortName")
        .toList()
    )
    return {row["k"]: row["s"] for row in rows}


def load_written_by(g: GraphTraversalSource) -> set[tuple[str, str]]:
    """`(work sourceKey, person sourceKey)` of the `writtenBy` edges already there.

    Walks from the persons: there are a few hundred of them against thousands of
    works. `fold()` keeps a person without works in the result.
    """
    rows = (
        g.V().has("type", "person").has("sourceKey")
        .project("p", "w")
        .by("sourceKey")
        .by(__.in_("writtenBy").has("type", "receptionWork").values("sourceKey").fold())
        .toList()
    )
    return {(work, row["p"]) for row in rows for work in row["w"]}


def load_verse_ids(g: GraphTraversalSource, books: Iterable[str]) -> dict[str, int]:
    rows = (
        g.V().has("type", "verse").has("bookShort", P.within(list(books)))
        .project("k", "id")
        .by(__.coalesce(__.values("caption"), __.constant("")))
        .by(T.id)
        .toList()
    )
    return {row["k"]: int(row["id"]) for row in rows}


def chunks(items: list[Any], size: int) -> Iterator[list[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


# `createdBy` of the vertices this import makes: it has no run vertex to name
ACTOR = "script:import_biblindex.py"
CREATED_WEIGHT = 200


def new_props(label: str, props: dict[str, Any]) -> dict[str, Any]:
    """Validated properties plus `createdAt` / `createdBy`, which the server's create tools would
    set and the writes here, going straight to the graph, have to set themselves."""
    return {**props, **created_props(label, ACTOR)}


def estimate_props(props: dict[str, Any]) -> int:
    """Rough bytecode weight of one `property(key, value)` chain, with those `new_props` adds."""
    return CREATED_WEIGHT + sum(len(key) + len(str(value)) + 24 for key, value in props.items())


def size_chunks(
    items: list[Any], weight: Any, budget: int = REQUEST_BUDGET_BYTES
) -> Iterator[list[Any]]:
    """Split into requests that stay under the payload budget.

    An item heavier than the whole budget still goes out on its own — one
    oversized request is better than silently dropping data.
    """
    batch: list[Any] = []
    total = 0
    for item in items:
        item_weight = weight(item)
        if batch and (total + item_weight > budget or len(batch) >= MAX_ITEMS_PER_REQUEST):
            yield batch
            batch, total = [], 0
        batch.append(item)
        total += item_weight
    if batch:
        yield batch


def create_vertices(
    g: GraphTraversalSource, label: str, batch: list[dict[str, Any]]
) -> None:
    """Create one request worth of vertices; properties are already validated."""
    t = g
    for props in batch:
        t = t.add_v(label).property("type", label)
        for key, value in new_props(label, props).items():
            t = t.property(key, value)
    t.iterate()


class Writer:
    """Holds the connection and keeps writing across a dropped socket.

    A retry cannot simply repeat the request: the traversal may well have been
    committed before the socket died. So after reconnecting it asks the graph
    which keys of that batch are already there and sends only the rest. Without
    this, one network hiccup in a ten-minute run either loses a batch or
    duplicates it, and both are invisible until much later.
    """

    def __init__(self, g: GraphTraversalSource) -> None:
        self.g = g
        self.reconnects = 0

    async def _reconnect(self) -> None:
        self.reconnects += 1
        print("  connection dropped — reconnecting and reconciling…")
        self.g = await get_g_for_tests()

    async def write(
        self,
        create: Any,
        batch: list[Any],
        label: str,
        key_property: str,
        key_of: Any,
    ) -> int:
        """Send one batch, reconciling by key if the connection drops."""
        try:
            create(self.g, batch)
            return len(batch)
        except Exception as exc:
            if not _is_closed_connection_error(exc):
                raise
            await self._reconnect()
            keys = [key_of(item) for item in batch]
            landed = set(
                self.g.V().has("type", label)
                .has(key_property, P.within(keys))
                .values(key_property)
                .toList()
            )
            rest = [item for item in batch if key_of(item) not in landed]
            if rest:
                create(self.g, rest)
            # Either way the whole batch is in the graph now.
            return len(batch)


def create_passages_with_edges(
    g: GraphTraversalSource, batch: list[dict[str, Any]]
) -> None:
    """Create passages together with their edges, one traversal per batch.

    Vertex and edges land in the same transaction, so an interrupted run never
    leaves a passage that is not attached to its work.
    """
    t = g
    for i, item in enumerate(batch):
        passage = f"p{i}"
        t = t.add_v("receptionPassage").property("type", "receptionPassage")
        for key, value in new_props("receptionPassage", item["props"]).items():
            t = t.property(key, value)
        t = t.as_(passage)
        t = t.V(item["work_id"]).as_(f"w{i}").add_e("contains").from_(f"w{i}").to(passage)
        if item["target_id"] is not None:
            t = (
                t.V(item["target_id"]).as_(f"t{i}")
                .add_e("refersTo").from_(passage).to(f"t{i}")
            )
    t.iterate()


def load_group_members(g: GraphTraversalSource) -> dict[str, set[str]]:
    """`{verseGroup caption: verse captions it already contains}`.

    `fold()` always yields a list, so a group with no members keeps its row —
    unlike a bare `values(...)`, which would drop it from the projection.
    """
    rows = (
        g.V().has("type", "verseGroup")
        .project("caption", "members")
        .by(__.coalesce(__.values("caption"), __.constant("")))
        .by(__.out("contains").has("type", "verse").values("caption").fold())
        .toList()
    )
    return {row["caption"]: set(row["members"]) for row in rows}


def missing_member_pairs(
    captions: Iterable[str],
    group_ids: dict[str, int],
    existing: dict[str, set[str]],
    verse_ids: dict[str, int],
    verses_in_order: list[str],
) -> list[tuple[int, int]]:
    """`(group id, verse id)` edges that are needed and not there yet.

    Covers the groups that already existed as well as the new ones: a group whose
    members were never linked is the same dead end for a `verse -> passage`
    traversal, whoever created it.
    """
    pairs: list[tuple[int, int]] = []
    for caption in sorted(set(captions)):
        group_id = group_ids.get(caption)
        if group_id is None:
            continue
        linked = existing.get(caption, set())
        for member in group_members(caption, verses_in_order):
            if member not in linked and member in verse_ids:
                pairs.append((group_id, verse_ids[member]))
    return pairs


def link_edges(g: GraphTraversalSource, label: str, pairs: list[tuple[int, int]]) -> None:
    """Create one request worth of `source -label-> target` edges."""
    t = g
    for i, (source_id, target_id) in enumerate(pairs):
        t = t.V(source_id).as_(f"s{i}")
        t = t.V(target_id).as_(f"t{i}").add_e(label).from_(f"s{i}").to(f"t{i}")
    t.iterate()


def link_group_members(g: GraphTraversalSource, pairs: list[tuple[int, int]]) -> None:
    """Create one request worth of `verseGroup -contains-> verse` edges."""
    link_edges(g, "contains", pairs)


def load_work_author_fields(g: GraphTraversalSource, keys: list[str]) -> dict[str, dict[str, Any]]:
    """`{work sourceKey: {field: value}}` of the author-derived work fields.

    Meant for the handful of corrected works: `within` costs one index lookup per key.
    """
    if not keys:
        return {}
    rows = (
        g.V().has("sourceKey", P.within(keys)).has("type", "receptionWork")
        .project("k", "p")
        .by("sourceKey")
        .by(__.valueMap(*AUTHOR_DERIVED_WORK_PROPS))
        .toList()
    )
    return {row["k"]: {k: v[0] for k, v in row["p"].items()} for row in rows}


def fix_work(g: GraphTraversalSource, vertex_id: int, to_set: dict[str, Any], to_drop: list[str]) -> None:
    for key, value in to_set.items():
        g.V(vertex_id).property(key, value).iterate()
    for key in to_drop:
        g.V(vertex_id).properties(key).drop().iterate()


def unlink_edges(g: GraphTraversalSource, label: str, pairs: list[tuple[int, int]]) -> None:
    """Drop `source -label-> target` edges, one traversal per pair."""
    for source_id, target_id in pairs:
        g.V(source_id).outE(label).where(__.inV().hasId(target_id)).drop().iterate()


def set_captions(g: GraphTraversalSource, batch: list[tuple[int, str]]) -> None:
    """Set the caption of one request worth of vertices, `(internal id, caption)`."""
    set_property(g, "caption", batch)


def set_property(g: GraphTraversalSource, key: str, batch: list[tuple[int, Any]]) -> None:
    """Set one property on one request worth of vertices, `(internal id, value)`."""
    t = g
    for vertex_id, value in batch:
        t = t.V(vertex_id).property(key, value)
    t.iterate()


# --- the import --------------------------------------------------------------


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source-dir", default=DEFAULT_SOURCE_DIR,
                        help=f"directory with the three CSV files (default: {DEFAULT_SOURCE_DIR})")
    parser.add_argument("--work-id", action="append", dest="work_ids",
                        help="restrict to this biblIndex work id (repeatable)")
    parser.add_argument("--limit", type=int, help="import at most this many quotations")
    parser.add_argument("--update-captions", action="store_true",
                        help="also rewrite captions of passages already in the graph")
    parser.add_argument("--update-locus-levels", action="store_true",
                        help="also set locusLevels on passages already in the graph")
    parser.add_argument("--apply", action="store_true", help="write (default: dry run)")
    parser.add_argument("--log", help="write a JSON report to this file")
    args = parser.parse_args()

    works_by_id = {w["id"]: w for w in read_csv(f"{args.source_dir}/biblindex-works.csv")}
    authors = read_authors(args.source_dir)
    overrides = read_work_authors()
    quotations_path = f"{args.source_dir}/biblindex-quotations.csv"
    table_short_names = {**read_short_names(SHORT_NAMES_PATH),
                         **read_short_names(EXTRA_AUTHORS_PATH)}
    for work_id, ids in overrides.items():
        unknown = [i for i in ids if i not in authors]
        if unknown:
            raise ValueError(f"{WORK_AUTHORS_PATH.name}: work {work_id} names unknown authors {unknown}")

    wanted_works = set(args.work_ids or [])
    rows: list[dict[str, str]] = []
    for row in iter_quotations(quotations_path):
        if wanted_works and row["work_id"] not in wanted_works:
            continue
        rows.append(row)
        if args.limit and len(rows) >= args.limit:
            break

    print(f"quotations selected : {len(rows)}")
    if not rows:
        print("Nothing to import.")
        return 0

    used_work_ids = sorted({row["work_id"] for row in rows})
    unknown_works = [w for w in used_work_ids if w not in works_by_id]
    print(f"works referenced    : {len(used_work_ids)}"
          + (f" ({len(unknown_works)} missing from works.csv)" if unknown_works else ""))

    all_captions = Counter(
        work_caption(works_by_id[w], set(), work_author_names(works_by_id[w], authors, overrides))
        for w in used_work_ids if w in works_by_id
    )
    collisions = {caption for caption, n in all_captions.items() if n > 1}

    g = await get_g_for_tests()

    existing_work_ids = load_keyed_ids(g, "receptionWork", "sourceKey")
    existing_passages = load_passages(g)
    existing_levels = load_passage_locus_levels(g) if args.update_locus_levels else {}
    existing_person_ids = load_keyed_ids(g, "person", "sourceKey")
    graph_short_names = load_person_short_names(g)
    existing_written_by = load_written_by(g)
    group_ids = load_keyed_ids(g, "verseGroup", "caption")
    books = sorted({row["start_book"].strip() for row in rows if row["start_book"].strip()})
    verse_ids = load_verse_ids(g, books)
    verses_in_order = sorted(verse_ids, key=verse_sort_key)

    print(f"books referenced    : {', '.join(books)}")
    print(f"verses available    : {len(verse_ids)}")
    print(f"verseGroups present : {len(group_ids)}")
    print(f"works present       : {len(existing_work_ids)}")
    print(f"persons present     : {len(existing_person_ids)}")
    print(f"passages present    : {len(existing_passages)}\n")

    # --- plan ---------------------------------------------------------------
    # Authors of the selected works. A person already in the graph keeps the
    # shortName it has there — it may have been corrected by hand.
    author_ids_by_work = {
        work_id: work_author_ids(works_by_id[work_id], authors, overrides)
        for work_id in used_work_ids if work_id in works_by_id
    }
    used_author_ids = sorted(
        {a for ids in author_ids_by_work.values() for a in ids},
        key=lambda a: (not a.isdigit(), int(a) if a.isdigit() else 0, a),
    )
    short_names: dict[str, str] = {}
    persons_to_create: list[dict[str, Any]] = []
    missing_short_names: list[str] = []
    for author_id in used_author_ids:
        key = person_key(authors[author_id])
        short = graph_short_names.get(key) or table_short_names.get(author_id)
        if not short:
            missing_short_names.append(author_id)
            short = authors[author_id]["name"].strip()
        short_names[author_id] = short
        if key not in existing_person_ids:
            persons_to_create.append(
                validate_and_fix_properties("person", person_props(authors[author_id], short))
            )
    written_by_expected = {
        (f"{SOURCE}:{work_id}", person_key(authors[author_id]))
        for work_id, ids in author_ids_by_work.items()
        for author_id in ids
    }
    written_by_needed = sorted(written_by_expected - existing_written_by)
    # Edges the import made that no longer hold — the attribution was corrected in
    # biblindex-work-authors.csv. Only persons with a sourceKey are seen here, i.e.
    # the import's own, so a hand-made writtenBy to another person is never touched.
    selected_work_keys = {f"{SOURCE}:{work_id}" for work_id in author_ids_by_work}
    written_by_stale = sorted(
        pair for pair in existing_written_by
        if pair[0] in selected_work_keys and pair not in written_by_expected
    )

    works_to_create: list[dict[str, Any]] = []
    work_caption_by_id: dict[str, str] = {}
    for work_id in used_work_ids:
        work = works_by_id.get(work_id)
        if not work:
            continue
        caption = work_caption(work, collisions, work_author_names(work, authors, overrides))
        work_caption_by_id[work_id] = caption
        if f"{SOURCE}:{work_id}" not in existing_work_ids:
            works_to_create.append(
                validate_and_fix_properties(
                    "receptionWork", work_props(work, authors, caption, overrides)
                )
            )

    # Works already in the graph whose attribution was corrected: the fields that
    # come from the author (caption, TLG number, dating) follow the correction.
    work_fixes: list[tuple[int, dict[str, Any], list[str]]] = []
    fixable = [w for w in used_work_ids
               if w in overrides and w in works_by_id and f"{SOURCE}:{w}" in existing_work_ids]
    current = load_work_author_fields(g, [f"{SOURCE}:{w}" for w in fixable])
    for work_id in fixable:
        key = f"{SOURCE}:{work_id}"
        wanted = work_props(works_by_id[work_id], authors, work_caption_by_id[work_id], overrides)
        to_set = {k: wanted[k] for k in AUTHOR_DERIVED_WORK_PROPS
                  if k in wanted and current[key].get(k) != wanted[k]}
        to_drop = [k for k in AUTHOR_DERIVED_WORK_PROPS
                   if k not in wanted and k in current[key]]
        if to_set or to_drop:
            work_fixes.append((existing_work_ids[key], to_set, to_drop))

    planned: list[dict[str, Any]] = []
    groups_needed: set[str] = set()
    groups_used: set[str] = set()
    skipped_existing = 0
    unresolved: Counter[str] = Counter()
    unresolved_examples: dict[str, str] = {}
    unparsed_pages = 0
    caption_updates: list[tuple[int, str]] = []
    caption_examples: list[tuple[str, str]] = []
    levels_updates: list[tuple[int, str]] = []

    for row in rows:
        source_key = f"{SOURCE}:{row['quotation_id']}"
        work = works_by_id.get(row["work_id"])
        abbrev = (row["work_abbreviation"].strip()
                  or (work["abbreviation"].strip() if work else "")
                  or (work["latinName"][:24] if work else ""))
        author = author_prefix(author_ids_by_work.get(row["work_id"], []), short_names)

        if source_key in existing_passages:
            skipped_existing += 1
            if args.update_captions:
                vertex_id, old = existing_passages[source_key]
                new = passage_caption(row, abbrev, author)
                if new != old:
                    caption_updates.append((vertex_id, new))
                    if len(caption_examples) < 3:
                        caption_examples.append((old, new))
            if args.update_locus_levels:
                vertex_id, old_levels = existing_levels[source_key]
                new_levels = locus_levels(row)
                if new_levels and new_levels != old_levels:
                    levels_updates.append((vertex_id, new_levels))
            continue

        props = validate_and_fix_properties(
            "receptionPassage", passage_props(row, work, abbrev, author)
        )
        if row["pos_start_page"].strip() and "pageStart" not in props:
            unparsed_pages += 1

        target = target_caption(row)
        if target is None:
            unresolved["malformed reference"] += 1
            unresolved_examples.setdefault("malformed reference", row["reference"])
        elif target[0] == "verse" and target[1] not in verse_ids:
            unresolved["verse not in graph"] += 1
            unresolved_examples.setdefault("verse not in graph", target[1])
            target = None
        elif target[0] == "verseGroup":
            groups_used.add(target[1])
            if target[1] not in group_ids:
                groups_needed.add(target[1])

        planned.append({"row": row, "props": props, "target": target})

    # Member edges are counted for the groups this import links to, new and old
    # alike: an existing group that was never linked to its verses is the same
    # dead end for a `verse -> receptionPassage` traversal.
    existing_members = load_group_members(g)
    member_edges_needed = sum(
        1
        for caption in groups_used
        for member in group_members(caption, verses_in_order)
        if member not in existing_members.get(caption, set()) and member in verse_ids
    )
    groups_to_relink = sum(
        1
        for caption in groups_used - groups_needed
        if any(
            member not in existing_members.get(caption, set()) and member in verse_ids
            for member in group_members(caption, verses_in_order)
        )
    )

    print(f"works to create     : {len(works_to_create)}")
    print(f"persons to create   : {len(persons_to_create)} (authors of the selected works)")
    print(f"writtenBy to create : {len(written_by_needed)}")
    if written_by_stale:
        print(f"writtenBy to drop   : {len(written_by_stale)} (attribution corrected: "
              + ", ".join(f"{w} -> {p}" for w, p in written_by_stale[:5]) + ")")
    if work_fixes:
        print(f"works to correct    : {len(work_fixes)} (author-derived fields)")
        for _, to_set, to_drop in work_fixes:
            print(f"                      {to_set.get('caption', '')} "
                  f"set {sorted(to_set)}" + (f" drop {to_drop}" if to_drop else ""))
    if missing_short_names:
        print(f"no shortName        : {len(missing_short_names)} authors, full name used "
              f"(ids {', '.join(missing_short_names[:10])}) — add them to {SHORT_NAMES_PATH.name}")
    if args.update_captions:
        print(f"captions to update  : {len(caption_updates)}")
        for old, new in caption_examples:
            print(f"                      {old}\n                   -> {new}")
    if args.update_locus_levels:
        print(f"locusLevels to set  : {len(levels_updates)}"
              + (f" ({Counter(v for _, v in levels_updates).most_common(1)[0][0]} the commonest)"
                 if levels_updates else ""))
    print(f"verseGroups to create: {len(groups_needed)}")
    print(f"passages to create  : {len(planned)}")
    print(f"passages skipped    : {skipped_existing} (already in the graph)")
    print(f"edges to create     : {len(planned)} contains, "
          f"{sum(1 for p in planned if p['target'])} refersTo")
    print(f"                      {member_edges_needed} verseGroup -contains-> verse "
          f"over {len(groups_used)} groups"
          + (f", {groups_to_relink} of them pre-existing and unlinked"
             if groups_to_relink else ""))
    if unparsed_pages:
        print(f"non-numeric pages   : {unparsed_pages} (kept in `citation` only)")
    for reason, count in unresolved.most_common():
        print(f"unlinked            : {count} — {reason} (e.g. {unresolved_examples[reason]!r})")

    if not args.apply:
        print("\nDry run. Re-run with --apply to write.")
        return 0

    # --- apply --------------------------------------------------------------
    report: dict[str, Any] = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "quotations_selected": len(rows),
        "skipped_existing": skipped_existing,
        "unlinked": dict(unresolved),
        "works_created": 0,
        "persons_created": 0,
        "written_by_edges": 0,
        "captions_updated": 0,
        "locus_levels_set": 0,
        "verse_groups_created": 0,
        "group_member_edges": 0,
        "passages_created": 0,
    }
    writer = Writer(g)

    try:
        if works_to_create:
            print(f"\ncreating {len(works_to_create)} works…")
            for batch in size_chunks(works_to_create, estimate_props):
                report["works_created"] += await writer.write(
                    lambda g, b: create_vertices(g, "receptionWork", b),
                    batch, "receptionWork", "sourceKey", lambda p: p["sourceKey"],
                )
                print(f"  {report['works_created']}/{len(works_to_create)}", end="\r", flush=True)
            print()
            existing_work_ids = load_keyed_ids(writer.g, "receptionWork", "sourceKey")

        if persons_to_create:
            print(f"creating {len(persons_to_create)} persons…")
            for batch in size_chunks(persons_to_create, estimate_props):
                report["persons_created"] += await writer.write(
                    lambda g, b: create_vertices(g, "person", b),
                    batch, "person", "sourceKey", lambda p: p["sourceKey"],
                )
            existing_person_ids = load_keyed_ids(writer.g, "person", "sourceKey")

        if written_by_needed:
            print(f"linking {len(written_by_needed)} receptionWork -writtenBy-> person edges…")

            def written_by_ids(keys: list[tuple[str, str]]) -> list[tuple[int, int]]:
                return [(existing_work_ids[w], existing_person_ids[p]) for w, p in keys]

            for batch in chunks(written_by_needed, EDGE_BATCH_SIZE):
                try:
                    link_edges(writer.g, "writtenBy", written_by_ids(batch))
                except Exception as exc:
                    if not _is_closed_connection_error(exc):
                        raise
                    await writer._reconnect()
                    # Read back what landed, so nothing is linked twice.
                    landed = load_written_by(writer.g)
                    rest = [pair for pair in batch if pair not in landed]
                    if rest:
                        link_edges(writer.g, "writtenBy", written_by_ids(rest))
                report["written_by_edges"] += len(batch)

        if written_by_stale:
            print(f"dropping {len(written_by_stale)} stale writtenBy edges…")
            unlink_edges(writer.g, "writtenBy", [
                (existing_work_ids[w], existing_person_ids[p]) for w, p in written_by_stale
            ])
            report["written_by_dropped"] = len(written_by_stale)

        if work_fixes:
            print(f"correcting {len(work_fixes)} works…")
            for vertex_id, to_set, to_drop in work_fixes:
                fix_work(writer.g, vertex_id, to_set, to_drop)
            report["works_corrected"] = len(work_fixes)

        if caption_updates:
            print(f"updating {len(caption_updates)} passage captions…")
            for batch in chunks(caption_updates, EDGE_BATCH_SIZE):
                try:
                    set_captions(writer.g, batch)
                except Exception as exc:
                    if not _is_closed_connection_error(exc):
                        raise
                    await writer._reconnect()
                    set_captions(writer.g, batch)  # setting a value twice is harmless
                report["captions_updated"] += len(batch)
                print(f"  {report['captions_updated']}/{len(caption_updates)}",
                      end="\r", flush=True)
            print()

        if levels_updates:
            print(f"setting locusLevels on {len(levels_updates)} passages…")
            for batch in chunks(levels_updates, EDGE_BATCH_SIZE):
                try:
                    set_property(writer.g, "locusLevels", batch)
                except Exception as exc:
                    if not _is_closed_connection_error(exc):
                        raise
                    await writer._reconnect()
                    set_property(writer.g, "locusLevels", batch)  # setting twice is harmless
                report["locus_levels_set"] += len(batch)
                print(f"  {report['locus_levels_set']}/{len(levels_updates)}",
                      end="\r", flush=True)
            print()

        if groups_needed:
            print(f"creating {len(groups_needed)} verseGroups…")
            group_props = [
                validate_and_fix_properties("verseGroup", {"caption": caption})
                for caption in sorted(groups_needed)
            ]
            for batch in size_chunks(group_props, estimate_props):
                report["verse_groups_created"] += await writer.write(
                    lambda g, b: create_vertices(g, "verseGroup", b),
                    batch, "verseGroup", "caption", lambda p: p["caption"],
                )
            group_ids = load_keyed_ids(writer.g, "verseGroup", "caption")

        # Recomputed from the graph, so a resumed run links exactly what is missing.
        pairs = missing_member_pairs(
            groups_used, group_ids, existing_members, verse_ids, verses_in_order
        )
        if pairs:
            print(f"linking {len(pairs)} verseGroup -contains-> verse edges…")
            for batch in chunks(pairs, EDGE_BATCH_SIZE):
                try:
                    link_group_members(writer.g, batch)
                except Exception as exc:
                    if not _is_closed_connection_error(exc):
                        raise
                    await writer._reconnect()
                    # Membership is read back, so re-sending what landed is a no-op.
                    remaining = missing_member_pairs(
                        groups_used, group_ids, load_group_members(writer.g),
                        verse_ids, verses_in_order,
                    )
                    for rest in chunks(remaining, EDGE_BATCH_SIZE):
                        link_group_members(writer.g, rest)
                    report["group_member_edges"] = len(pairs)
                    break
                report["group_member_edges"] += len(batch)

        to_write: list[dict[str, Any]] = []
        for item in planned:
            target = item["target"]
            target_id = None
            if target:
                target_id = (verse_ids if target[0] == "verse" else group_ids).get(target[1])
            to_write.append(
                {
                    "props": item["props"],
                    "work_id": existing_work_ids[f"{SOURCE}:{item['row']['work_id']}"],
                    "target_id": target_id,
                }
            )

        if to_write:
            print(f"creating {len(to_write)} passages with their edges…")
        for batch in size_chunks(
            to_write,
            lambda item: estimate_props(item["props"]) + 2 * EDGE_STEP_WEIGHT,
        ):
            report["passages_created"] += await writer.write(
                create_passages_with_edges,
                batch, "receptionPassage", "sourceKey",
                lambda item: item["props"]["sourceKey"],
            )
            print(f"  {report['passages_created']}/{len(to_write)}", end="\r", flush=True)
        print()
    finally:
        report["finished_at"] = datetime.now().isoformat(timespec="seconds")
        report["reconnects"] = writer.reconnects
        if args.log:
            with open(args.log, "w", encoding="utf-8") as fh:
                json.dump(report, fh, ensure_ascii=False, indent=2, sort_keys=True)
            print(f"report written to {args.log}")

    print(f"\nDone. works +{report['works_created']}, "
          f"persons +{report['persons_created']}, "
          f"writtenBy +{report['written_by_edges']}, "
          f"captions updated {report['captions_updated']}, "
          f"locusLevels set {report['locus_levels_set']}, "
          f"verseGroups +{report['verse_groups_created']}, "
          f"passages +{report['passages_created']}, "
          f"group member edges +{report['group_member_edges']}.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(asyncio.run(main()))
