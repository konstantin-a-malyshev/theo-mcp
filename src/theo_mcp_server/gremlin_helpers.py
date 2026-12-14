from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from gremlin_python.process.graph_traversal import __
from gremlin_python.process.traversal import T, P, Scope, TextP, Order
from gremlin_python.process.graph_traversal import GraphTraversalSource
from mcp.server.fastmcp import Context
from mcp.server.session import ServerSession

from .gremlin_client import AppContext, get_g
from .schema import (
    ALLOWED_EDGE_LABELS, CORRECTION_PROPS, CORRECTION_SERVICE_ENDS, CORRECTION_SERVICE_FIELDS,
    TEST_VERDICTS,
    ALLOWED_PROPS, ANALYSIS_REVIEW_DEFAULT, ANALYSIS_REVIEW_FIELDS, ANALYSIS_REVIEW_STATUSES,
    FAILURE_KINDS, FAILURE_PROPS, LABELS_CANON, NOTION_BUILD_RUN_MODES, NOTION_BUILD_RUN_ROLES,
    RUN_STATUSES,
)
from .validation import normalize_label, normalize_edge_label, validate_and_fix_properties
from . import reception_classification as rc
from .corrections import Journal, check_actor, created_props, now, quote_journal

logger = logging.getLogger(__name__)

# Valid quotation statuses
VALID_QUOTATION_STATUSES = ["new", "suspended", "processed"]

def validate_quotation_status(status: str) -> None:
    """Validate that the given status is a valid quotation status."""
    if status not in VALID_QUOTATION_STATUSES:
        raise ValueError(f"Invalid status: {status}. Must be one of: {', '.join(VALID_QUOTATION_STATUSES)}")

direct_reverse_mapping = {
    "next"          : "previous",
    "isSupportedBy" : "supports",
    "isChallengedBy": "challenges",
    "refersTo"      : "isReferredBy",
    "contains"      : "isContainedIn",
}

backward_reverse_mapping = {
    "previous"      : "next",
    "supports"      : "isSupportedBy",
    "challenges"    : "isChallengedBy",
    "isReferredBy"  : "refersTo",
    "isContainedIn" : "contains",
}

# Names under which incoming edges are *shown* when a vertex is read. Kept apart
# from `direct_reverse_mapping`, which also decides what the create tools accept
# in their `relationships` parameter: an analysis is linked to its passage by
# `create_reception_passage_analysis` alone.
read_only_reverse_mapping = {
    "analyzes"      : "isAnalyzedBy",
    "failedOn"      : "failedIn",
    "tests"         : "isTestedBy",
}

# Edges that only their own tool makes and that are never changed by hand: a test's link to
# what it tested (`create_test`). merge_vertices still carries them over to the vertex kept.
PROTECTED_EDGE_LABELS = ("tests",)


def refuse_protected_edge(edge_label: str) -> None:
    if edge_label in PROTECTED_EDGE_LABELS:
        raise ValueError(f"A {edge_label} edge is made by its own tool (create_test) and never changed by hand")

def reverse_direct_relationship_keys(data: dict[str, Any]) -> dict[str, Any]:
    reversed_dict = {}
    for key, value in data.items():
        new_key = direct_reverse_mapping.get(key, read_only_reverse_mapping.get(key, key))
        reversed_dict[new_key] = value
    return reversed_dict

def reverse_backward_relationship_keys(data: dict[str, Any]) -> dict[str, Any]:
    reversed_dict = {}
    for key, value in data.items():
        new_key = backward_reverse_mapping.get(key, key)  # Use original key if not in mapping
        reversed_dict[new_key] = value
    return reversed_dict

def filter_direct_relationships(data: dict[str, Any]) -> dict[str, Any]:
    filtered_dict = {}
    for key, value in data.items():
        if key in direct_reverse_mapping:
            filtered_dict[key] = value
    return filtered_dict

def filter_backward_relationships(data: dict[str, Any]) -> dict[str, Any]:
    filtered_dict = {}
    for key, value in data.items():
        if key in backward_reverse_mapping:
            filtered_dict[key] = value
    return filtered_dict

def flatten_value_map(raw: dict[Any, Any]) -> dict[str, Any]:
    """Flatten valueMap(True) output into JSON-friendly keys/values."""
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if k == T.id:
            out["internal_id"] = v
        elif k == T.label:
            out["label"] = v
        else:
            key = str(k)
            if isinstance(v, list) and len(v) == 1:
                out[key] = v[0]
            else:
                out[key] = v
    return out

def search_vertices(g: GraphTraversalSource, types: list[str], search_text: str, limit: int = 10) -> list[dict[str, Any]]:
    """Search for vertices by substring within specified types."""
    t = g.V().has('type', P.within(types)).has('caption', TextP.containing(search_text))

    raw_list = t.limit(limit).valueMap(True).toList()
    return [flatten_value_map(r) for r in raw_list]

def _filter_by_corpus_path(t: Any, has_corpus_path: bool | None) -> Any:
    """receptionWork traversers narrowed by whether `corpusPath` is filled
    (an empty string is not); `None` keeps all.
    """
    if has_corpus_path is True:
        return t.has("corpusPath").not_(__.has("corpusPath", ""))
    if has_corpus_path is False:
        return t.or_(__.hasNot("corpusPath"), __.has("corpusPath", ""))
    return t


def _filter_by_work_date(
    t: Any,
    date_not_before_max: int | None = None,
    date_not_after_max: int | None = None,
) -> Any:
    """receptionWork traversers narrowed by their dates; both limits combine with AND.

    `date_not_before_max`: `dateNotBefore` <= the limit (the work may be that early).
    `date_not_after_max`: `dateNotAfter` <= the limit (the work is certainly that early).
    A work lacking the property passes that limit: an undated work is not known to
    fall outside the period. `None` keeps all.
    """
    if date_not_before_max is not None:
        t = t.or_(
            __.hasNot("dateNotBefore"),
            __.has("dateNotBefore", P.lte(date_not_before_max)),
        )
    if date_not_after_max is not None:
        t = t.or_(
            __.hasNot("dateNotAfter"),
            __.has("dateNotAfter", P.lte(date_not_after_max)),
        )
    return t


def list_reception_works(
    g: GraphTraversalSource,
    has_corpus_path: bool | None = None,
    offset: int = 0,
    limit: int = 100,
    date_not_before_max: int | None = None,
    date_not_after_max: int | None = None,
) -> list[dict[str, Any]]:
    """List receptionWorks, optionally filtered by whether `corpusPath` is filled
    and by `dateNotBefore` / `dateNotAfter` (see `_filter_by_work_date`).

    `has_corpus_path=True` keeps only works already linked to a file of the
    normalized corpus, `False` only those still unmatched; `None` keeps all.
    An empty string counts as unfilled. Ordered by caption so that paging with
    `offset` is stable across calls.
    """
    if offset < 0:
        raise ValueError(f"offset must be >= 0, got {offset}")
    if limit <= 0:
        raise ValueError(f"limit must be > 0, got {limit}")

    t = _filter_by_work_date(
        _filter_by_corpus_path(g.V().has("type", "receptionWork"), has_corpus_path),
        date_not_before_max,
        date_not_after_max,
    )

    raw_list = (
        t.order().by("caption", Order.asc)
        .range_(offset, offset + limit)
        .valueMap(True)
        .toList()
    )
    return [flatten_value_map(r) for r in raw_list]

def get_vertices_by_type(g: GraphTraversalSource, type: str, limit: int = 10) -> list[dict[str, Any]]:
    """Get vertices of a given type."""
    t = g.V().has('type', type)
    raw_list = t.limit(limit).valueMap(True).toList()
    return [flatten_value_map(r) for r in raw_list]

def get_vertices_by_captions(g: GraphTraversalSource, captions: list[str]) -> list[dict[str, Any]]:
    t = g.V().has("caption", P.within(captions))
    raw_list = t.valueMap(True).toList()
    return [flatten_value_map(r) for r in raw_list]

def get_vertices_by_caption(g: GraphTraversalSource, caption: str, limit: int = 10) -> list[dict[str, Any]]:
    """Resolve a vertex caption into up to `limit` matches."""
    t = g.V().has("caption", caption)

    raw_list = t.limit(limit).valueMap(True).toList()
    return [flatten_value_map(r) for r in raw_list]

def get_unique_vertex_by_caption(g: GraphTraversalSource, caption: str) -> dict[str, Any]:
    matches = get_vertices_by_caption(g, caption, limit=2)
    if not matches:
        raise ValueError(f"Vertex not found for caption={caption}")
    if len(matches) > 1:
        raise ValueError(
            f"Ambiguous vertex caption={caption}. Matches: {matches}."
        )
    return matches[0]

def create_vertex_and_connect_by_captions(
    g: GraphTraversalSource,
    label: str,
    properties: dict[str, Any],
    edges_out : dict[str, list[str]] | None = None,
    edges_in  : dict[str, list[str]] | None = None,
    reasons: dict[str, str] | None = None,
    created_by: str | None = None,
) -> dict[str, Any]:
    """
    Create a vertex, then connect it to existing vertices identified by their *captions*.

    - edges_out: new -> targets
    - edges_in:  sources -> new
    - reasons: caption of the other end -> `reason` kept on the supports / challenges edge to it
    - created_by: the actor stored as `createdBy` on a correctable vertex
    """
    reasons = reasons or {}
    ends = {c for d in (edges_out, edges_in) for cs in (d or {}).values() for c in cs}
    if set(reasons) - ends:
        raise ValueError(f"reasons for captions that are not linked: {sorted(set(reasons) - ends)}")
    for d in (edges_out, edges_in):
        for edge_label, captions in (d or {}).items():
            for cap in captions:
                if cap in reasons:
                    check_edge_reason(edge_label, reasons[cap])

    created = create_vertex(g, label=label, properties=properties, created_by=created_by)["created"]
    new_internal_id = int(created["internal_id"])

    results: dict[str, Any] = {"created": created, "edges_created": []}

    # Try to ensure that all the targets/sources exist first
    if edges_out:
        for edge_label, captions in edges_out.items():
            for cap in captions:
                get_unique_vertex_by_caption(g, cap)
    if edges_in:
        for edge_label, captions in edges_in.items():
            for cap in captions:
                get_unique_vertex_by_caption(g, cap)
            
    # Now create the edges
    if edges_out:
        for edge_label, captions in edges_out.items():
            for cap in captions:
                target = get_unique_vertex_by_caption(g, cap)
                result = create_edge(g, edge_label, new_internal_id, target["internal_id"], reasons.get(cap))
                results["edges_created"].append(result)

    if edges_in:
        for edge_label, captions in edges_in.items():
            for cap in captions:
                source = get_unique_vertex_by_caption(g, cap)
                result = create_edge(g, edge_label, source["internal_id"], new_internal_id, reasons.get(cap))
                results["edges_created"].append(result)
    return results

def is_vertex_existing_by_caption(
    g: GraphTraversalSource, caption: str, label: str | None = None
) -> bool:
    """Return True if any vertex with the given caption (and optional label) exists.

    Only the vertex id is fetched to avoid GraphBinary deserialization of full
    Vertex objects, which can fail with `KeyError: DataType.custom` against
    JanusGraph.
    """
    t = g.V().has("caption", caption)
    if label is not None:
        t = t.hasLabel(label)
    return bool(t.limit(1).id_().toList())


def create_vertex(
    g: GraphTraversalSource, label: str, properties: dict[str, Any], created_by: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    """Create a vertex; a correctable one also gets `createdAt` (now, or `created_at` when the
    caller has already put that moment into the caption) and `createdBy`."""
    label = normalize_label(label)
    props = validate_and_fix_properties(label, properties, require_required=True)
    props.update(created_props(label, created_by, created_at))

    if is_vertex_existing_by_caption(g, props["caption"], label):
        raise ValueError(f"Vertex already exists: label={label} caption={props['caption']}")

    t = g.addV(label).property("type", label)
    for k, v in props.items():
        t = t.property(k, v)
    created_raw = t.valueMap(True).next()
    return {"created": flatten_value_map(created_raw)}

def read_vertex_with_edges(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """Read vertex by id and include all in/out edges with their vertexes."""

    raw = g.V(id).valueMap(True).toList()
    if not raw:
        raise ValueError(f"Vertex not found: id={id}")

    vertex = flatten_value_map(raw[0])

    out_edges = (
        g.V(id).outE().group()
        .by(__.label())
        .by(__.inV().project("label", "id", "caption")
            .by(__.label())
            .by(T.id)
            .by(__.values("caption"))
            .fold()
        )
        .toList()
    )

    in_edges = (
        g.V(id).inE().group()
        .by(__.label())
        .by(__.outV().project("label", "id", "caption")
            .by(__.label())
            .by(T.id)
            .by(__.values("caption"))
            .fold()
        )
        .toList()
    )

    vertex['relationships'] = {**out_edges[0], **reverse_direct_relationship_keys(in_edges[0])}

    reasons = (
        g.V(id).bothE().has("reason")
        .project("relationship", "direction", "otherCaption", "reason")
        .by(__.label())
        .by(__.choose(__.outV().hasId(id), __.constant("out"), __.constant("in")))
        .by(__.otherV().values("caption"))
        .by(__.values("reason"))
        .toList()
    )
    if reasons:
        vertex["reasons"] = [
            {"relationship": direct_reverse_mapping.get(r["relationship"], r["relationship"]) if r["direction"] == "in" else r["relationship"],
             "otherCaption": r["otherCaption"], "reason": r["reason"]}
            for r in reasons
        ]

    return vertex

# Fields of the containing receptionWork that are returned alongside a passage.
RECEPTION_WORK_SUMMARY_PROPS = ("caption", "tlgAuthorId", "corpusPath", "ctsUrn", "corpusLocator")


def read_reception_passage_with_work(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """Read a receptionPassage with its edges, plus a summary of its receptionWork.

    The summary carries just enough to locate the text in the normalized corpus.
    Every property read is wrapped in `coalesce` because most of them are empty
    until the work is matched to the corpus, and a `by()` that yields nothing
    would drop the whole row.
    """
    passage = read_vertex_with_edges(g, id)

    t = (
        g.V(id)
        .in_("contains")
        .has("type", "receptionWork")
        .project("internal_id", *RECEPTION_WORK_SUMMARY_PROPS)
        .by(T.id)
    )
    for prop in RECEPTION_WORK_SUMMARY_PROPS:
        t = t.by(__.coalesce(__.values(prop), __.constant("")))

    works = t.toList()
    passage["receptionWork"] = works[0] if works else None
    return passage


def delete_vertex_by_id(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """Delete a vertex (and all incident edges) by id."""
    raw = g.V(id).valueMap(True).toList()
    if not raw:
        raise ValueError(f"Vertex not found: id={id}")

    g.V(id).drop().iterate()
    return {"deleted": True, "id": int(id)}

def is_vertex_existing_by_id(g: GraphTraversalSource, id: int, label: str | None = None) -> bool:
    """Check if a vertex exists by id."""
    raw = g.V(id).valueMap(True).toList()
    return bool(raw)

def get_vertex_by_id(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """Get a vertex by id."""
    raw = g.V(id).valueMap(True).toList()
    if not raw:
        raise ValueError(f"Vertex not found: id={id}")
    return flatten_value_map(raw[0])

EDGE_REASON_LABELS = ("isSupportedBy", "isChallengedBy", "supports", "challenges")


def check_edge_reason(edge_label: str, reason: Any, source_label: str | None = None,
                      target_label: str | None = None) -> str:
    """`reason` says why an edge is there: on supports / challenges edges, on the refersTo from
    an interpretation to an analysis that only reports the reading, and on the refersTo from a
    notionGroup to a notion it does not contain (why the notion matters to the group)."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason must be a non-empty string")
    label = normalize_edge_label(edge_label)
    reported = (label == "refersTo" and source_label == "interpretation"
                and target_label == "receptionPassageAnalysis")
    referenced = label == "refersTo" and source_label == "notionGroup" and target_label == "notion"
    if label not in EDGE_REASON_LABELS and not (reported or referenced):
        raise ValueError(
            "reason belongs on a supports / challenges edge, on an interpretation's refersTo "
            f"to a receptionPassageAnalysis or on a notionGroup's refersTo to a notion, not on {edge_label}")
    return reason.strip()


def incoming_name(edge_label: str) -> str:
    """An edge's name as its target vertex reads it (`isSupportedBy` -> `supports`)."""
    return direct_reverse_mapping.get(edge_label, read_only_reverse_mapping.get(edge_label, edge_label))


def journal_edge(
    journal: Journal | None, sign: str, edge_label: str,
    source: dict[str, Any], target: dict[str, Any], reason: Any = None, old_reason: Any = None,
) -> None:
    """Note an edge change at both ends, each seeing it from its side; `source` / `target`
    are {internal_id, label, caption}."""
    if journal is None:
        return
    journal.edge(source["internal_id"], source["label"], target["label"], sign, edge_label,
                 target.get("caption", ""), reason, old_reason)
    journal.edge(target["internal_id"], target["label"], source["label"], sign, incoming_name(edge_label),
                 source.get("caption", ""), reason, old_reason)


def create_edge(
    g: GraphTraversalSource, edge_label: str, source_vertex_id: int, target_vertex_id: int,
    reason: str | None = None, journal: Journal | None = None,
) -> dict[str, Any]:
    """Connect two existing vertices with an edge; `reason` (see check_edge_reason) is kept on it.
    With a `journal`, the edge is noted at both ends as a correction."""
    e = normalize_edge_label(edge_label)
    refuse_protected_edge(e)
    source = get_vertex_by_id(g, source_vertex_id)
    target = get_vertex_by_id(g, target_vertex_id)
    if reason is not None:
        reason = check_edge_reason(e, reason, source.get("label"), target.get("label"))

    t = g.V(source_vertex_id).as_("a") \
        .V(target_vertex_id).as_("b") \
        .add_e(e).from_("a").to("b")
    if reason is not None:
        t = t.property("reason", reason)
    t.iterate()
    journal_edge(journal, "+", e, {**source, "internal_id": source_vertex_id},
                 {**target, "internal_id": target_vertex_id}, reason)

    return {
        "edge_created": {
            "edge_label": e,
            **({"reason": reason} if reason is not None else {}),
            "source": {"label": source["label"], "internal_id": source.get("id"), "caption": source.get("caption")},
            "target": {"label": target["label"], "internal_id": target.get("id"), "caption": target.get("caption")},
        }
    }

def build_notion_groups_tree(g: GraphTraversalSource, includeNotions: bool) -> dict[str, Any]:
    """Get a multiple-level tree of all parentless "notionGroup" vertices with their nested "notionGroups" without nested notions."""
    
    if includeNotions:
        paths = (
            g.V().has('type',P.within('notionGroup', 'notion')).not_(__.inE('contains')).as_('root')
                .union(
                    __.identity().path().by('caption'),
                    __.repeat(__.out('contains').has('type', P.within('notionGroup', 'notion'))).emit().path().by('caption')
                )
        ).toList()
    else:
        paths = (
            g.V().has('type','notionGroup').not_(__.inE('contains')).as_('root')
                .union(
                    __.identity().path().by('caption'),
                    __.repeat(__.out('contains').has('type', 'notionGroup')).emit().path().by('caption')
                )
        ).toList()

    def build_tree(paths):
        tree = {}
        for item in paths:
            methods = dir(item)
            path = item.objects
            current = tree
            
            for vertex in path:
                if vertex not in current:
                    current[vertex] = {}
                current = current[vertex]
        
        return tree

    return build_tree(paths)

def get_subgraph_by_captions(g: GraphTraversalSource, captions: list[str]) -> dict[str, Any]:
    """Return induced subgraph for the given vertex captions.

    Output:
        {
            "vertices": [ {internal_id, label, caption, ...}, ... ],
            "edges":    [ {label, from_id, to_id}, ... ],
            "missing":  [caption, ...],          # captions with no match
            "ambiguous": {caption: count, ...},  # captions with >1 match
        }

    Only edges whose both endpoints belong to the requested set are returned.
    """
    if not captions:
        raise ValueError("captions must be a non-empty list")

    raw_vertices = g.V().has("caption", P.within(captions)).valueMap(True).toList()
    vertices = [flatten_value_map(r) for r in raw_vertices]

    counts: dict[str, int] = {}
    for v in vertices:
        cap = v.get("caption")
        if cap is not None:
            counts[cap] = counts.get(cap, 0) + 1

    missing = [c for c in captions if c not in counts]
    ambiguous = {c: n for c, n in counts.items() if n > 1}

    # TODO: ids is built from ALL matched vertices, including duplicates when a caption
    #   is ambiguous. The edge traversal below will then find edges between those phantom
    #   duplicates and include them in the returned `edges` list. The sole current caller
    #   (create_diagram_by_captions) guards against this by checking `ambiguous` before
    #   consuming `edges`, but any future caller that skips that check will get a corrupted
    #   subgraph with no exception raised. Consider clearing `edges` or raising inside
    #   this helper when `ambiguous` is non-empty.
    ids = [int(v["internal_id"]) for v in vertices]
    edges: list[dict[str, Any]] = []
    if len(ids) >= 2:
        raw_edges = (
            g.V(*ids).as_("from")
            .outE().as_("e")
            .inV().as_("to")
            .where(__.select("to").hasId(P.within(ids)))
            .select("from", "e", "to")
            .by(T.id)
            .by(__.label())
            .by(T.id)
            .dedup()
            .toList()
        )
        # TODO: The dedup key is (edge_label, from_id, to_id), not the edge element id.
        #   This silently collapses parallel edges of the same type between the same vertex
        #   pair into one. JanusGraph allows multiple edges with the same label between the
        #   same vertices (create_edge() has no duplicate guard), so this data loss can
        #   occur in practice. Fix: use the edge element id as the dedup key, or at minimum
        #   document this limitation clearly.
        seen: set[tuple] = set()
        for row in raw_edges:
            key = (row["e"], int(row["from"]), int(row["to"]))
            if key not in seen:
                seen.add(key)
                edges.append({
                    "label": row["e"],
                    "from_id": int(row["from"]),
                    "to_id": int(row["to"]),
                })

    return {
        "vertices": vertices,
        "edges": edges,
        "missing": missing,
        "ambiguous": ambiguous,
    }


def caption_note(old_caption: str, new_caption: str) -> str:
    """The journal line that keeps a vertex's former caption."""
    return f'caption: "{old_caption}" → "{new_caption}"'


def change_caption(
    g: GraphTraversalSource, old_caption: str, new_caption: str, journal: Journal | None = None,
) -> dict[str, Any]:
    """Change the caption of a vertex; with a `journal`, as a correction."""
    vertex = get_unique_vertex_by_caption(g, old_caption)
    g.V(vertex["internal_id"]).property("caption", new_caption).iterate()
    out: dict[str, Any] = {"updated": True, "internal_id": vertex["internal_id"], "new_caption": new_caption}
    if journal is not None:
        if new_caption != old_caption:
            journal.field(vertex["internal_id"], vertex["label"], "caption",
                          caption_note(old_caption, new_caption))
        out["corrections"] = journal.write(g)
    return out

def update_vertex_properties_by_caption(
    g: GraphTraversalSource,
    label: str,
    caption: str,
    properties: dict[str, Any],
    journal: Journal | None = None,
) -> dict[str, Any]:
    """Update properties of the unique vertex with the given caption and label.
    With a `journal`, the properties whose value changes are journaled as a correction."""
    label = normalize_label(label)
    props = validate_and_fix_properties(label, properties, require_required=False)
    if not props:
        raise ValueError("No properties to update")

    id = get_unique_vertex_id_by_caption(g, caption, label)
    current = get_vertex_by_id(g, id) if journal is not None else {}
    t = g.V(id)
    for k, v in props.items():
        t = t.property(k, v)
    t.iterate()
    if journal is None:
        return read_vertex_with_edges(g, id)
    for k, v in props.items():
        if current.get(k) != v:
            journal.field(id, label, k)
    written = journal.write(g)
    return {**read_vertex_with_edges(g, id), "corrections": written}

def get_unique_vertex_id_by_caption(g: GraphTraversalSource, caption: str, label: str) -> int:
    """Return the unique vertex id for a given caption and label, or raise."""
    ids = g.V().has("caption", caption).hasLabel(label).id_().toList()
    if not ids:
        raise ValueError(f"Vertex not found: label={label} caption={caption}")
    if len(ids) > 1:
        raise ValueError(f"Ambiguous vertex caption={caption} label={label}")
    return ids[0]

EDGE_EXPORT_KEYS = (
    "label",
    "source_id",
    "source_type",
    "source_caption",
    "target_id",
    "target_type",
    "target_caption",
    "properties",
)


def _by_edge_export(t: Any) -> Any:
    """Attach the endpoint projections used by `export_edges_for_types`.

    `coalesce` is mandatory on every `values(...)`: inside `project(...)` a `by()`
    traversal that yields nothing drops the *whole row* silently, so a vertex
    without a `caption` (or without `type`) would make its edges vanish from the
    backup without any error.
    """
    return (
        t.by(__.label())
        .by(__.outV().id_())
        .by(__.coalesce(__.outV().values("type"), __.outV().label()))
        .by(__.coalesce(__.outV().values("caption"), __.constant("")))
        .by(__.inV().id_())
        .by(__.coalesce(__.inV().values("type"), __.inV().label()))
        .by(__.coalesce(__.inV().values("caption"), __.constant("")))
        .by(__.valueMap())
    )


def export_vertices_by_type(g: GraphTraversalSource, type: str) -> list[dict[str, Any]]:
    """Read every vertex of the given `type` with all its properties.

    Selection goes through the `type` property rather than `hasLabel`, because
    JanusGraph does not index vertex labels.
    """
    raw = g.V().has("type", type).valueMap(True).toList()
    return [flatten_value_map(r) for r in raw]


def _drop_edge_labels(t: Any, excluded_edge_labels: list[str]) -> Any:
    """Filter unwanted edge labels *server-side*.

    This must happen before `project(...)`: the excluded set is dominated by the
    `next` chain between verses, which is one edge per verse and would otherwise
    be shipped over the wire only to be thrown away.
    """
    if not excluded_edge_labels:
        return t
    return t.not_(__.hasLabel(*excluded_edge_labels))


def _drop_edge_triples(
    t: Any, excluded_edge_triples: list[tuple[str, str, str]]
) -> Any:
    """Filter out whole `(source type, label, target type)` shapes *server-side*.

    Same reason as `_drop_edge_labels`: these shapes are the ones an import of an
    excluded vertex type rebuilds by itself, and they are dominated by the
    reception passages — one `contains` and one `refersTo` each, tens of thousands
    of both — which must not cross the wire only to be thrown away.

    The filter matches on the *shape*, not on the label alone, because `contains`
    and `refersTo` also carry the notion structure and the hand-made links from
    notions to verses, which no import can rebuild.
    """
    for source_type, label, target_type in excluded_edge_triples:
        t = t.not_(
            __.hasLabel(label)
            .where(__.outV().has("type", source_type))
            .where(__.inV().has("type", target_type))
        )
    return t


def export_edges_for_types(
    g: GraphTraversalSource,
    types: list[str],
    excluded_edge_labels: list[str] | None = None,
    excluded_edge_triples: list[tuple[str, str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Read every edge of the graph except the excluded labels and shapes.

    Three disjoint passes, all driven by the indexed `type` property:

    1. outgoing edges of the exported vertices;
    2. incoming ones whose source is *not* exported (`verse -> notion`);
    3. edges between two non-exported vertices (`verse -isParallelTo-> verse`),
       which neither of the first two passes can see.

    No dedup — parallel edges are real data and must survive the round trip.
    """
    types = list(types)
    excluded = list(excluded_edge_labels or [])
    triples = list(excluded_edge_triples or [])
    other_types = sorted(set(LABELS_CANON.values()) - set(types))

    def _filtered(t: Any) -> Any:
        return _drop_edge_triples(_drop_edge_labels(t, excluded), triples)

    outgoing = _by_edge_export(
        _filtered(g.V().has("type", P.within(types)).outE())
        .project(*EDGE_EXPORT_KEYS)
    ).toList()

    incoming = _by_edge_export(
        _filtered(g.V().has("type", P.within(types)).inE())
        .where(__.not_(__.outV().has("type", P.within(types))))
        .project(*EDGE_EXPORT_KEYS)
    ).toList()

    between_others: list[Any] = []
    if other_types:
        between_others = _by_edge_export(
            _filtered(g.V().has("type", P.within(other_types)).outE())
            .where(__.inV().has("type", P.within(other_types)))
            .project(*EDGE_EXPORT_KEYS)
        ).toList()

    return [dict(row) for row in outgoing + incoming + between_others]


def count_vertices(g: GraphTraversalSource, types: list[str] | None = None) -> int:
    """Count all vertices, or only those carrying one of the given `type` values."""
    t = g.V() if types is None else g.V().has("type", P.within(list(types)))
    return int(t.count().next())


def move_notion_to_group(
    g: GraphTraversalSource, notion_caption: str, notion_group_caption: str,
    journal: Journal | None = None,
) -> dict[str, Any]:
    """Move a notion to another notionGroup. Removes any existing incoming
    `contains` edges from notionGroups and adds a `contains` edge from the
    target group to the notion. With a `journal`, as a correction.
    """
    notion_id = get_unique_vertex_id_by_caption(g, notion_caption, "notion")
    group_id = get_unique_vertex_id_by_caption(g, notion_group_caption, "notionGroup")
    notion = {"internal_id": notion_id, "label": "notion", "caption": notion_caption}
    stayed = False
    if journal is not None:
        for old in (g.V(notion_id).in_("contains").hasLabel("notionGroup")
                    .project("internal_id", "caption").by(T.id).by(__.values("caption")).toList()):
            if old["internal_id"] == group_id:
                stayed = True
            else:
                journal_edge(journal, "-", "contains", {**old, "label": "notionGroup"}, notion)

    removed = (
        g.V(notion_id)
        .inE("contains")
        .where(__.outV().hasLabel("notionGroup"))
        .count()
        .next()
    )
    (
        g.V(notion_id)
        .inE("contains")
        .where(__.outV().hasLabel("notionGroup"))
        .drop()
        .iterate()
    )

    create_edge(g, "contains", group_id, notion_id, journal=None if stayed else journal)

    out: dict[str, Any] = {
        "moved": True,
        "notion": {"caption": notion_caption, "internal_id": notion_id},
        "notionGroup": {"caption": notion_group_caption, "internal_id": group_id},
        "removed_previous_group_edges": int(removed),
    }
    if journal is not None:
        out["corrections"] = journal.write(g)
    return out



# --- reception passage listing -----------------------------------------------

# How many verses one range query may cover. The limit is about what the *result*
# costs, not the range: every passage of the range goes through one server-side
# `dedup().order()`, and a whole Gospel already means some 70 000 of them (~13 s).
# A Psalter-wide range killed the backend outright in testing — BerkeleyJE answers
# the interrupt of a timed-out traversal by invalidating its whole environment, so
# the Gremlin server then needs a restart. Refusing the query here is the guard.
MAX_VERSE_RANGE = 1000

# Fields of the containing receptionWork returned next to each listed passage.
LISTED_WORK_SUMMARY_PROPS = ("caption", "corpusPath", "ctsUrn", "corpusLocator")


def _locate_verse(g: GraphTraversalSource, caption: str) -> dict[str, Any]:
    """`{internal_id, caption, importIndex, bookShort}` of the verse with that caption.

    `importIndex` is what the range is expressed in: it runs contiguously over the
    whole Bible in canonical order, so the verses between two captions are exactly
    the indexes between theirs — no per-chapter verse counts needed.
    """
    rows = (
        g.V().has("caption", caption).has("type", "verse")
        .project("internal_id", "caption", "importIndex", "bookShort")
        .by(T.id)
        .by(__.coalesce(__.values("caption"), __.constant("")))
        .by(__.coalesce(__.values("importIndex"), __.constant(-1)))
        .by(__.coalesce(__.values("bookShort"), __.constant("")))
        .toList()
    )
    if not rows:
        raise ValueError(f"Verse not found: caption={caption}")
    if len(rows) > 1:
        raise ValueError(f"Ambiguous verse caption={caption}")
    row = rows[0]
    row["internal_id"] = int(row["internal_id"])
    row["importIndex"] = int(row["importIndex"])
    if row["importIndex"] < 0:
        raise ValueError(
            f"Verse caption={caption} carries no importIndex, so it cannot bound a range"
        )
    return row


def _range_verse_ids(
    g: GraphTraversalSource, start: dict[str, Any], end: dict[str, Any]
) -> list[Any]:
    """Internal ids of the verses of a range, found by walking `next` from its start.

    The walk costs one adjacency read per verse (~0.3 s for 900 verses). It trusts
    the `next` chain only as far as it yields exactly the `importIndex` values of
    the range: a broken or forked chain would otherwise lose verses silently, so
    anything else falls back to the scan.

    The scan uses `between` deliberately: a composite index cannot answer a range,
    so it reads all the vertices the `byType` index yields — a flat 2-3 s whatever
    the range's width. A `within(...)` list of indexes the composite
    `verseByImportIndex` index *can* serve costs ~0.4 s per value instead.
    """
    expected = list(range(start["importIndex"], end["importIndex"] + 1))

    t = g.V(start["internal_id"])
    if len(expected) > 1:
        # the inner dedup keeps parallel `next` edges from multiplying traversers
        t = t.emit().repeat(__.out("next").dedup()).times(len(expected) - 1)
    rows = (
        t.project("id", "importIndex")
        .by(T.id)
        .by(__.coalesce(__.values("importIndex"), __.constant(-1)))
        .toList()
    )
    if sorted(int(row["importIndex"]) for row in rows) == expected:
        return [row["id"] for row in rows]

    logger.warning(
        "`next` chain does not match importIndex between %s and %s, scanning instead",
        start["caption"], end["caption"],
    )
    return (
        g.V().has("type", "verse")
        .has("importIndex", P.between(start["importIndex"], end["importIndex"] + 1))
        .id_()
        .toList()
    )


def _resolve_verse_range(
    g: GraphTraversalSource, start_caption: str, end_caption: str | None
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """(start, end, summary) of the range from `start_caption` to `end_caption`
    (omitted: the single verse), checked against canonical order and MAX_VERSE_RANGE."""
    start = _locate_verse(g, start_caption)
    end = (
        start
        if not end_caption or end_caption == start_caption
        else _locate_verse(g, end_caption)
    )
    if end["importIndex"] < start["importIndex"]:
        raise ValueError(
            f"Empty verse range: {end['caption']} precedes {start['caption']} "
            "in canonical order"
        )
    verse_count = end["importIndex"] - start["importIndex"] + 1
    if verse_count > MAX_VERSE_RANGE:
        raise ValueError(
            f"Verse range too wide: {verse_count} verses from {start['caption']} to "
            f"{end['caption']}, at most {MAX_VERSE_RANGE} are allowed. Query it in parts."
        )
    summary = {
        "startCaption": start["caption"],
        "endCaption": end["caption"],
        "startImportIndex": start["importIndex"],
        "endImportIndex": end["importIndex"],
        "verseCount": verse_count,
    }
    return start, end, summary


def _verse_range_targets(
    g: GraphTraversalSource,
    start: dict[str, Any],
    end: dict[str, Any],
    include_verse_groups: bool,
) -> Any:
    """The vertices a passage may point at to count for the range: its verses and,
    unless switched off, the verse groups containing one of them.
    """
    t = g.V(_range_verse_ids(g, start, end))
    if include_verse_groups:
        t = t.union(__.identity(), __.in_("contains").has("type", "verseGroup"))
    return t.dedup()


def _excluded_target_ids(g: GraphTraversalSource, captions: list[str]) -> list[Any]:
    """Internal ids of the verses / verse groups bearing exactly these captions.

    An unknown caption is an error: ignored, a typo would silently exclude nothing.
    """
    ids: list[Any] = []
    for caption in captions:
        # one indexed lookup per caption, `type` rather than the unindexed label
        found = (
            g.V().has("caption", caption)
            .has("type", P.within(["verse", "verseGroup"]))
            .id_()
            .toList()
        )
        if not found:
            raise ValueError(f"No verse or verseGroup to exclude: caption={caption}")
        ids.extend(found)
    return ids


def _drop_referring_to(t: Any, target_ids: list[Any]) -> Any:
    """Passage traversers minus those with a `refersTo` edge to one of the targets."""
    if not target_ids:
        return t
    return t.not_(__.out("refersTo").hasId(P.within(target_ids)))


def _drop_analyzed(t: Any, analyst: str | None, version: str | None) -> Any:
    """Passage traversers minus those with an analysis matching all that is given:
    `analyst` (a substring) and `version` (exact). With neither, nothing is dropped.
    """
    if analyst is None and version is None:
        return t
    # one analysis has to match both, so both filters sit on the same traverser
    analysis = __.in_(ANALYSIS_EDGE).has("type", ANALYSIS_LABEL)
    if version is not None:
        analysis = analysis.has("classificationVersion", version)
    if analyst is not None:
        analysis = analysis.has("analyst", TextP.containing(analyst))
    return t.not_(analysis)


def _drop_failed_on(t: Any, analyst: str | None, version: str | None) -> Any:
    """Passage traversers minus those a run failed on, matching all that is given:
    `analyst` (a substring) and `version` (exact). With neither, nothing is dropped.
    """
    if analyst is None and version is None:
        return t
    run = __.in_(FAILED_ON_EDGE).has("type", RUN_LABEL)
    if version is not None:
        run = run.has("classificationVersion", version)
    if analyst is not None:
        run = run.has("analyst", TextP.containing(analyst))
    return t.not_(run)


def _project_listed_passages(t: Any) -> Any:
    """Passage traversers -> `{properties, receptionWork, refersTo}` rows."""
    work_summary = __.in_("contains").has("type", "receptionWork").project(
        "internal_id", *LISTED_WORK_SUMMARY_PROPS
    ).by(T.id)
    for prop in LISTED_WORK_SUMMARY_PROPS:
        work_summary = work_summary.by(__.coalesce(__.values(prop), __.constant("")))

    return (
        t.project("properties", "receptionWork", "refersTo")
        .by(__.valueMap(True))
        .by(__.coalesce(work_summary, __.constant(None)))
        .by(
            __.out("refersTo")
            .project("type", "caption")
            .by(__.coalesce(__.values("type"), __.constant("")))
            .by(__.coalesce(__.values("caption"), __.constant("")))
            .fold()
        )
    )


def _shape_listed_passage(item: dict[str, Any]) -> dict[str, Any]:
    passage = flatten_value_map(item["properties"])
    work = item["receptionWork"]
    if isinstance(work, dict):
        work = {**work, "internal_id": int(work["internal_id"])}
    passage["receptionWork"] = work
    passage["refersTo"] = item["refersTo"]
    return passage


def list_reception_passages(
    g: GraphTraversalSource,
    start_verse_caption: str | None = None,
    end_verse_caption: str | None = None,
    reception_work_caption: str | None = None,
    include_verse_groups: bool = True,
    offset: int = 0,
    limit: int = 50,
    exclude_verse_captions: list[str] | None = None,
    has_corpus_path: bool | None = None,
    not_analyzed_by: str | None = None,
    not_analyzed_under_version: str | None = None,
    not_failed_on_by: str | None = None,
    not_failed_on_under_version: str | None = None,
    work_date_not_before_max: int | None = None,
    work_date_not_after_max: int | None = None,
) -> dict[str, Any]:
    """ReceptionPassages, paged by `offset`/`limit`, optionally narrowed to those
    referring to a verse of a range and/or contained in one receptionWork.

    `work_date_not_before_max` / `work_date_not_after_max` keep the passages whose
    containing work has `dateNotBefore` / `dateNotAfter` <= the limit, or lacks that
    date (an undated work may still belong to the period); given both, both hold. A passage contained in no work does not match. Like
    `has_corpus_path`, not a criterion: on its own it leaves `total` None.

    `exclude_verse_captions` drops the passages that point (`refersTo`) at a verse
    or verse group with one of these captions. The match is on the target itself:
    excluding the group "Jn 2" keeps the passages naming "Jn 2:1".

    `has_corpus_path` keeps the passages whose containing work has (True) or lacks
    (False) a `corpusPath`; a passage contained in no work matches neither. Like
    the exclusion it is not a criterion in the sense below: on its own it matches
    too many passages to sort or count. The page is then cut from the passages of
    the matching works, so that rare matches do not cost a scan of all passages.

    `not_analyzed_by` (substring of `analyst`) and `not_analyzed_under_version`
    drop the passages already analysed. Given both, only an analysis matching both
    drops its passage. Not a criterion either.

    `not_failed_on_by` and `not_failed_on_under_version` do the same with the runs
    that failed on a passage, by the run's `analyst` and `classificationVersion`.

    A passage reaches a verse in two ways — `receptionPassage -refersTo-> verse`
    and `receptionPassage -refersTo-> verseGroup -contains-> verse` — and both are
    followed unless `include_verse_groups` is off. The groups are deduplicated
    *before* the `refersTo` hop, not after: a whole-book group is contained by
    every verse of the range, and expanding it once per verse would re-read the
    same thousands of passages.

    With a criterion, `total` counts all the matches, not just the page, and the
    order is by caption, then internal id, so paging is stable across calls.

    Without any, the page is cut straight from the `type` index: `total` is None
    and the order is the storage's own. Sorting or counting every passage of the
    graph is heavy enough to hit the server's evaluation timeout, which takes the
    whole backend down — do not add either.
    """
    if offset < 0:
        raise ValueError(f"offset must be >= 0, got {offset}")
    if limit <= 0:
        raise ValueError(f"limit must be > 0, got {limit}")
    if end_verse_caption and not start_verse_caption:
        raise ValueError("endVerseCaption needs startVerseCaption")
    analyst = (not_analyzed_by or "").strip() or None
    version = (
        rc.normalize_classification_version(not_analyzed_under_version)
        if (not_analyzed_under_version or "").strip() else None
    )
    failed_by = (not_failed_on_by or "").strip() or None
    failed_version = (
        rc.normalize_classification_version(not_failed_on_under_version)
        if (not_failed_on_under_version or "").strip() else None
    )

    work_id = (
        get_unique_vertex_id_by_caption(g, reception_work_caption, "receptionWork")
        if reception_work_caption else None
    )

    verse_range: dict[str, Any] | None = None
    if start_verse_caption:
        start, end, verse_range = _resolve_verse_range(g, start_verse_caption, end_verse_caption)

    excluded_ids = _excluded_target_ids(g, exclude_verse_captions or [])

    result: dict[str, Any] = {
        "range": verse_range,
        "excludeVerseCaptions": exclude_verse_captions or [],
        "receptionWorkCaption": reception_work_caption or None,
        "hasCorpusPath": has_corpus_path,
        "workDateNotBeforeMax": work_date_not_before_max,
        "workDateNotAfterMax": work_date_not_after_max,
        "notAnalyzedBy": analyst,
        "notAnalyzedUnderVersion": version,
        "notFailedOnBy": failed_by,
        "notFailedOnUnderVersion": failed_version,
        "includeVerseGroups": include_verse_groups,
        "total": None,
        "offset": offset,
        "limit": limit,
    }

    if work_id is None and verse_range is None:
        if (has_corpus_path is None and work_date_not_before_max is None
                and work_date_not_after_max is None):
            passages = g.V().has("type", "receptionPassage")
        else:
            passages = (
                _filter_by_work_date(
                    _filter_by_corpus_path(g.V().has("type", "receptionWork"), has_corpus_path),
                    work_date_not_before_max,
                    work_date_not_after_max,
                )
                .out("contains").has("type", "receptionPassage")
            )
        passages = _drop_analyzed(_drop_referring_to(passages, excluded_ids), analyst, version)
        passages = _drop_failed_on(passages, failed_by, failed_version)
        page = passages.range_(offset, offset + limit)
        rows = _project_listed_passages(page).toList()
        result["passages"] = [_shape_listed_passage(row) for row in rows]
        return result

    if work_id is None:
        t = _verse_range_targets(g, start, end, include_verse_groups)
        if excluded_ids:
            # not worth expanding: a whole-book group alone holds thousands of passages
            t = t.hasId(P.without(excluded_ids))
        t = t.in_("refersTo").has("type", "receptionPassage")
    else:
        # One work holds far fewer passages than a range collects, so start there.
        t = g.V(work_id).out("contains").has("type", "receptionPassage")
        if verse_range is not None:
            targets = _verse_range_targets(g, start, end, include_verse_groups).id_().toList()
            t = t.where(__.out("refersTo").hasId(P.within(targets)))

    t = _drop_analyzed(_drop_referring_to(t.dedup(), excluded_ids), analyst, version)
    t = _drop_failed_on(t, failed_by, failed_version)
    if has_corpus_path is not None:
        t = t.where(
            _filter_by_corpus_path(
                __.in_("contains").has("type", "receptionWork"), has_corpus_path
            )
        )
    if work_date_not_before_max is not None or work_date_not_after_max is not None:
        t = t.where(
            _filter_by_work_date(
                __.in_("contains").has("type", "receptionWork"),
                work_date_not_before_max,
                work_date_not_after_max,
            )
        )

    rows = (
        t.order()
        .by(__.coalesce(__.values("caption"), __.constant("")), Order.asc)
        .by(T.id, Order.asc)
        .fold()
        .project("total", "passages")
        .by(__.count(Scope.local))
        .by(
            # `fold()` at the end is what keeps this row alive: a page past the
            # last passage yields no traverser, and an empty `by()` would drop
            # the whole projection silently.
            _project_listed_passages(__.range_(Scope.local, offset, offset + limit).unfold())
            .fold()
        )
        .toList()
    )

    row = rows[0] if rows else {"total": 0, "passages": []}
    result["total"] = int(row["total"])
    result["passages"] = [_shape_listed_passage(item) for item in row["passages"]]
    return result


# --- reception passage analyses ----------------------------------------------

ANALYSIS_LABEL = "receptionPassageAnalysis"
ANALYSIS_EDGE = "analyzes"

# The fields an analysis carries besides the dimensions and its three
# identifying fields (analyst, classificationVersion).
ANALYSIS_EXTRA_PROPS = (
    "textBefore",
    "textPassage",
    "textAfter",
    "translationEn",
    "translationRu",
    *rc.TOKEN_FIELDS,
    "durationSeconds",
    "costUsd",
    "referencePurpose",
    "contextPurpose",
    "contextQuestion",
    "contextAnswer",
    "contextRejectedAnswer",
    "referenceExegesis",
    "strainedDimensions",
    "opponents",
    "evidence",
    "analystNotes",
    "reviewStatus",
    "reviewer",
    "reviewedAt",
    "reviewNote",
)
# Fields stored as "; "-joined dimension ids and read back as lists.
_ANALYSIS_DIMENSION_LISTS = ("strainedDimensions", "failedDimensions")


def analysis_caption(passage_caption: str, created_at: str) -> str:
    """The caption of an analysis: its passage and the moment it was made."""
    return f"{passage_caption} @ {created_at}"


def _normalize_analysis_extras(properties: dict[str, Any]) -> dict[str, Any]:
    """The extra fields of an analysis -> stored values; None or "" clears one.

    The token counts, `durationSeconds` and `costUsd` are stored as numbers, the rest as strings.
    """
    unknown = set(properties) - set(ANALYSIS_EXTRA_PROPS)
    if unknown:
        raise ValueError(
            f"Unknown analysis properties: {sorted(unknown)}. Allowed: {list(ANALYSIS_EXTRA_PROPS)}. "
            "Dimensions go into `classification`."
        )
    out: dict[str, Any] = {}
    for key, raw in properties.items():
        if key in rc.TOKEN_FIELDS:
            out[key] = rc.normalize_token_count(raw, key)
        elif key == "durationSeconds":
            out[key] = rc.normalize_duration_seconds(raw)
        elif key == "costUsd":
            out[key] = rc.normalize_cost_usd(raw)
        elif key == "strainedDimensions":
            out[key] = rc.normalize_dimension_list(raw, key)
        elif key == "reviewStatus" and raw is not None and str(raw).strip():
            if str(raw).strip() not in ANALYSIS_REVIEW_STATUSES:
                raise ValueError(
                    f"Invalid reviewStatus {raw!r}. Must be one of: {list(ANALYSIS_REVIEW_STATUSES)} "
                    "(null sets it back to unreviewed)"
                )
            out[key] = str(raw).strip()
        elif key == "reviewedAt" and raw is not None and str(raw).strip():
            out[key] = rc.normalize_moment(raw, key)
        elif raw is None:
            out[key] = None
        elif isinstance(raw, (list, tuple)):
            out[key] = rc.VALUE_SEPARATOR.join(str(v).strip() for v in raw if str(v).strip()) or None
        else:
            out[key] = str(raw).strip() or None
    for key in ("translationEn", "translationRu"):
        if out.get(key) is not None:
            rc.check_passage_markup(out[key], key)
    return out


def _settle_review(current: dict[str, Any], extras: dict[str, Any]) -> dict[str, Any]:
    """The review fields of an analysis after a change, as `extras` completed.

    `current` is what is stored ({} for a new analysis). The status is `unreviewed`
    unless a verdict is given; clearing it also sets it back. A verdict needs a
    `reviewer`, and `reviewedAt` defaults to now whenever the verdict is new.
    `reviewer`, `reviewedAt` and `reviewNote` may be set at any status, a note on an
    unreviewed analysis included, and are never dropped by a change of status.
    """
    out = dict(extras)
    status = (extras["reviewStatus"] if "reviewStatus" in extras
              else current.get("reviewStatus")) or ANALYSIS_REVIEW_DEFAULT
    out["reviewStatus"] = status
    if status == ANALYSIS_REVIEW_DEFAULT:
        return out
    reviewer = extras["reviewer"] if "reviewer" in extras else current.get("reviewer")
    if not reviewer:
        raise ValueError(f"reviewStatus {status!r} needs a reviewer (a person's name)")
    if extras.get("reviewedAt") is None and (
        "reviewedAt" in extras or not current.get("reviewedAt")
        or current.get("reviewStatus") != status
    ):
        out["reviewedAt"] = rc.normalize_moment(None, "reviewedAt")
    return out


def shape_reception_passage_analysis(vertex: dict[str, Any]) -> dict[str, Any]:
    """A flat analysis vertex -> the public shape.

    The dimension properties are gathered into `classification`, keyed by the
    dimension ids the classification file uses, so a caller reads back exactly
    the shape it wrote. `strainedDimensions` and `failedDimensions` read back as
    lists.
    """
    out = {k: v for k, v in vertex.items() if not rc.is_dimension_property(k)}
    out["classification"] = rc.classification_view(vertex)
    for key in _ANALYSIS_DIMENSION_LISTS:
        stored = vertex.get(key)
        out[key] = [v.strip() for v in str(stored).split(";") if v.strip()] if stored else []
    return out


def read_reception_passage_analysis(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """Read an analysis with its edges, plus `{internal_id, caption}` of its passage."""
    analysis = shape_reception_passage_analysis(read_vertex_with_edges(g, id))
    passages = (
        g.V(id).out(ANALYSIS_EDGE).has("type", "receptionPassage")
        .project("internal_id", "caption")
        .by(T.id)
        .by(__.coalesce(__.values("caption"), __.constant("")))
        .toList()
    )
    analysis["receptionPassage"] = passages[0] if passages else None
    return analysis


def create_reception_passage_analysis(
    g: GraphTraversalSource,
    passage_caption: str,
    analyst: str,
    classification_version: str,
    classification: dict[str, Any] | None = None,
    properties: dict[str, Any] | None = None,
    run_caption: str | None = None,
    created_by: str | None = None,
) -> dict[str, Any]:
    """Create an analysis and link it to its passage (`analysis -analyzes-> passage`)
    and, with `run_caption`, to its run (`run -contains-> analysis`).

    Everything is validated, and the passage and run resolved, before the vertex
    is written, so a bad call leaves no analysis without a passage behind.
    """
    passage_id = get_unique_vertex_id_by_caption(g, passage_caption, "receptionPassage")
    run_id = get_unique_vertex_id_by_caption(g, run_caption, RUN_LABEL) if run_caption else None
    version = rc.normalize_classification_version(classification_version)
    moment = now()  # the caption carries `createdAt`, so both take one reading of the clock

    props: dict[str, Any] = {
        "caption": analysis_caption(passage_caption, moment),
        "analyst": rc.normalize_analyst(analyst),
        "classificationVersion": version,
    }
    dims = {k: v for k, v in rc.normalize_classification(classification or {}).items() if v is not None}
    extras = _settle_review({}, _normalize_analysis_extras(properties or {}))
    props.update(dims)
    props.update({k: v for k, v in extras.items() if v is not None})
    failed = rc.failed_dimensions(dims)
    if failed:
        props["failedDimensions"] = failed

    created = create_vertex(g, ANALYSIS_LABEL, props, created_by=created_by, created_at=moment)["created"]
    new_id = int(created["internal_id"])
    create_edge(g, ANALYSIS_EDGE, new_id, passage_id)
    if run_id is not None:
        create_edge(g, RUN_EDGE, run_id, new_id)
    return read_reception_passage_analysis(g, new_id)


def update_reception_passage_analysis(
    g: GraphTraversalSource,
    caption: str,
    classification: dict[str, Any] | None = None,
    analyst: str | None = None,
    classification_version: str | None = None,
    properties: dict[str, Any] | None = None,
    journal: Journal | None = None,
) -> dict[str, Any]:
    """Change some fields of an analysis; a None or "" value clears a dimension or extra.
    With a `journal`, the fields whose value changes are journaled as a correction.

    `failedDimensions` is recomputed from the dimensions the analysis ends up
    with.     """
    id = get_unique_vertex_id_by_caption(g, caption, ANALYSIS_LABEL)
    current = get_vertex_by_id(g, id)

    sets: dict[str, Any] = {}
    drops: list[str] = []

    if analyst is not None:
        sets["analyst"] = rc.normalize_analyst(analyst)
    if classification_version is not None:
        sets["classificationVersion"] = rc.normalize_classification_version(classification_version)

    changed_dims = rc.normalize_classification(classification or {})
    extras = _normalize_analysis_extras(properties or {})
    if any(k == "reviewStatus" or k in ANALYSIS_REVIEW_FIELDS for k in extras):
        extras = _settle_review(current, extras)
    for key, value in {**changed_dims, **extras}.items():
        if value is None:
            if key in current:
                drops.append(key)
        else:
            sets[key] = value

    if changed_dims:
        merged = {k: v for k, v in current.items() if rc.is_dimension_property(k)}
        merged.update(changed_dims)
        failed = rc.failed_dimensions({k: v for k, v in merged.items() if v is not None})
        if failed and failed != current.get("failedDimensions"):
            sets["failedDimensions"] = failed
        elif not failed and "failedDimensions" in current:
            drops.append("failedDimensions")

    if not sets and not drops:
        raise ValueError("Nothing to update")

    sets = validate_and_fix_properties(ANALYSIS_LABEL, sets, require_required=False)
    if sets:
        t = g.V(id)
        for k, v in sets.items():
            t = t.property(k, v)
        t.iterate()
    if drops:
        g.V(id).properties(*drops).drop().iterate()
    if journal is None:
        return read_reception_passage_analysis(g, id)
    for k, v in sets.items():
        if current.get(k) != v:
            journal.field(id, ANALYSIS_LABEL, k)
    for k in drops:
        journal.field(id, ANALYSIS_LABEL, k)
    written = journal.write(g)
    return {**read_reception_passage_analysis(g, id), "corrections": written}


def list_reception_passage_analyses(
    g: GraphTraversalSource,
    passage_caption: str | None = None,
    analyst: str | None = None,
    classification_version: str | None = None,
    offset: int = 0,
    limit: int = 50,
    with_failures: bool | None = None,
    run_caption: str | None = None,
    review_status: str | None = None,
    start_verse_caption: str | None = None,
    end_verse_caption: str | None = None,
    include_verse_groups: bool = True,
    exclude_verse_captions: list[str] | None = None,
    latest_only: bool = False,
    with_interpretation_build_run: bool | None = None,
) -> dict[str, Any]:
    """Analyses, newest first, optionally of one passage or run, by analyst or version.

    `start_verse_caption` / `end_verse_caption` keep the analyses of passages that
    refer to a verse of the range, directly or (unless `include_verse_groups` is
    off) through a verse group, as in `list_reception_passages`.
    `exclude_verse_captions` drops the analyses of passages that point at one of
    these verses or groups. `latest_only` keeps, of the matching analyses of each
    passage, the newest. `with_interpretation_build_run` keeps the analyses that some
    interpretationBuildRun analyzes (True) or that none does (False); with `latest_only`,
    it filters the newest analyses, so an older one never stands in for them.

    `analyst` matches a substring, so `model=claude-opus-5-5` or `human:` select
    a family of analysts. `with_failures` keeps only the analyses where some
    dimension carries a failure marker (True) or none does (False). `total`
    counts all matches, not just the page. `review_status` is "unreviewed",
    "accepted" or "rejected" (an analysis with no status counts as unreviewed).
    """
    if offset < 0:
        raise ValueError(f"offset must be >= 0, got {offset}")
    if limit <= 0:
        raise ValueError(f"limit must be > 0, got {limit}")
    review = (review_status or "").strip() or None
    if review is not None and review not in ANALYSIS_REVIEW_STATUSES:
        raise ValueError(
            f"Invalid reviewStatus {review_status!r}. Must be one of: {list(ANALYSIS_REVIEW_STATUSES)}"
        )

    passage_id = (
        get_unique_vertex_id_by_caption(g, passage_caption, "receptionPassage")
        if passage_caption else None
    )
    run_id = get_unique_vertex_id_by_caption(g, run_caption, RUN_LABEL) if run_caption else None
    if end_verse_caption and not start_verse_caption:
        raise ValueError("endVerseCaption needs startVerseCaption")
    verse_range = None
    if start_verse_caption:
        start, end, verse_range = _resolve_verse_range(g, start_verse_caption, end_verse_caption)
    excluded_ids = _excluded_target_ids(g, exclude_verse_captions or [])

    def range_passages() -> Any:
        t = _verse_range_targets(g, start, end, include_verse_groups)
        if excluded_ids:
            t = t.hasId(P.without(excluded_ids))
        return t.in_("refersTo").has("type", "receptionPassage").dedup()

    # with a run or a passage as well, the range is a filter on their analyses
    range_passage_ids = (
        range_passages().id_().toList()
        if verse_range is not None and (run_id is not None or passage_id is not None) else None
    )

    newest: dict[str, list] = {}  # the ids latest_only picks, found once

    def matches() -> Any:
        if run_id is not None:
            t = g.V(run_id).out(RUN_EDGE).has("type", ANALYSIS_LABEL)
            if passage_id is not None:
                t = t.where(__.out(ANALYSIS_EDGE).hasId(passage_id))
        elif passage_id is not None:
            t = g.V(passage_id).in_(ANALYSIS_EDGE).has("type", ANALYSIS_LABEL)
        elif verse_range is not None:
            t = range_passages().in_(ANALYSIS_EDGE).has("type", ANALYSIS_LABEL)
        else:
            t = g.V().has("type", ANALYSIS_LABEL)
        if range_passage_ids is not None:
            t = t.where(__.out(ANALYSIS_EDGE).hasId(P.within(range_passage_ids or [-1])))
        if excluded_ids:
            t = t.not_(__.out(ANALYSIS_EDGE).out("refersTo").hasId(P.within(excluded_ids)))
        if classification_version:
            t = t.has("classificationVersion", classification_version.strip())
        if analyst:
            t = t.has("analyst", TextP.containing(analyst))
        if with_failures is True:
            t = t.has("failedDimensions")
        elif with_failures is False:
            t = t.hasNot("failedDimensions")
        if review == "unreviewed":
            # analyses made before the field existed carry none
            t = t.or_(__.hasNot("reviewStatus"), __.has("reviewStatus", "unreviewed"))
        elif review is not None:
            t = t.has("reviewStatus", review)
        if latest_only:
            # the newest analysis of each passage, chosen here: `order().dedup().by(...)` on the
            # server sometimes kept an older one (the test for it failed one run in three)
            if "latest_ids" not in newest:
                rows = (
                    t.project("id", "passage", "createdAt")
                    .by(T.id)
                    .by(__.coalesce(__.out(ANALYSIS_EDGE).id_(), __.constant(-1)))
                    .by(__.coalesce(__.values("createdAt"), __.constant("")))
                    .toList()
                )
                best: dict[Any, tuple] = {}
                for row in rows:
                    key = (row["createdAt"], -int(row["id"]))  # a tie goes to the lower id
                    if row["passage"] == -1:  # linked to no passage: it is its own newest
                        best[("none", row["id"])] = (key, row["id"])
                    elif row["passage"] not in best or key > best[row["passage"]][0]:
                        best[row["passage"]] = (key, row["id"])
                newest["latest_ids"] = [i for _, i in best.values()]
            ids = newest["latest_ids"]
            t = g.V(ids) if ids else g.V().hasId(-1)
        if with_interpretation_build_run is True:
            t = t.where(__.in_(ANALYSIS_EDGE).has("type", INTERPRETATION_RUN_LABEL))
        elif with_interpretation_build_run is False:
            t = t.not_(__.in_(ANALYSIS_EDGE).has("type", INTERPRETATION_RUN_LABEL))
        return t

    total = int(matches().count().next())
    rows = (
        matches()
        .order()
        .by(__.coalesce(__.values("createdAt"), __.constant("")), Order.desc)
        .by(T.id, Order.asc)
        .range_(offset, offset + limit)
        .project("properties", "receptionPassage")
        .by(__.valueMap(True))
        .by(
            __.coalesce(
                __.out(ANALYSIS_EDGE).has("type", "receptionPassage")
                .project("internal_id", "caption")
                .by(T.id)
                .by(__.coalesce(__.values("caption"), __.constant(""))),
                __.constant(None),
            )
        )
        .toList()
    )

    analyses = []
    for row in rows:
        analysis = shape_reception_passage_analysis(flatten_value_map(row["properties"]))
        analysis["receptionPassage"] = row["receptionPassage"]
        analyses.append(analysis)
    out = {"total": total, "offset": offset, "limit": limit, "analyses": analyses}
    if verse_range is not None:
        out["range"] = verse_range
    return out


# --- reception passage analysis runs ------------------------------------------

RUN_LABEL = "receptionPassageAnalysisRun"
RUN_EDGE = "contains"
FAILED_ON_EDGE = "failedOn"

# Everything of a run besides `caption` and `startedAt`.
RUN_EXTRA_PROPS = tuple(sorted(ALLOWED_PROPS[RUN_LABEL] - {"caption", "startedAt"}))
_RUN_COUNTS = (
    "passagesSelected", "passagesStored", "passagesSkipped", "passagesFailed", *rc.TOKEN_FIELDS,
)


def _normalize_run_extras(properties: dict[str, Any]) -> dict[str, Any]:
    """The properties of a run -> stored values; None or "" clears one."""
    unknown = set(properties) - set(RUN_EXTRA_PROPS)
    if unknown:
        raise ValueError(
            f"Unknown run properties: {sorted(unknown)}. Allowed: {list(RUN_EXTRA_PROPS)}"
        )
    out: dict[str, Any] = {}
    for key, raw in properties.items():
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            out[key] = None
        elif key in _RUN_COUNTS:
            out[key] = rc.normalize_token_count(raw, key)
        elif key == "durationSeconds":
            out[key] = rc.normalize_duration_seconds(raw)
        elif key == "costUsd":
            out[key] = rc.normalize_cost_usd(raw)
        elif key == "finishedAt":
            out[key] = rc.normalize_moment(raw, key)
        elif key == "analyst":
            out[key] = rc.normalize_analyst(raw)
        elif key == "classificationVersion":
            out[key] = rc.normalize_classification_version(raw)
        elif key == "runStatus":
            if raw not in RUN_STATUSES:
                raise ValueError(f"Invalid runStatus {raw!r}. Must be one of: {list(RUN_STATUSES)}")
            out[key] = raw
        else:
            out[key] = str(raw).strip()
    return out


def _resolve_run_analyses(
    g: GraphTraversalSource, captions: list[str], run_id: int | None = None
) -> list[int]:
    """Ids of analyses to be added to a run, leaving out those it already has.

    An analysis is the product of one run, so one that another run contains is
    refused.
    """
    ids = []
    for caption in dict.fromkeys(captions):
        analysis_id = get_unique_vertex_id_by_caption(g, caption, ANALYSIS_LABEL)
        runs = g.V(analysis_id).in_(RUN_EDGE).has("type", RUN_LABEL).id_().toList()
        if run_id is not None and run_id in runs:
            continue
        if runs:
            raise ValueError(f"Analysis already belongs to another run: {caption}")
        ids.append(analysis_id)
    return ids


def _resolve_failed(
    g: GraphTraversalSource, failed: list[dict[str, Any]]
) -> dict[int, dict[str, str]]:
    """{passage id: edge properties}, everything checked before anything is written."""
    out: dict[int, dict[str, str]] = {}
    for item in failed:
        unknown = set(item) - {"passageCaption", *FAILURE_PROPS}
        if unknown:
            raise ValueError(f"Unknown keys of a failed passage: {sorted(unknown)}")
        values = {k: str(item.get(k) or "").strip() for k in ("passageCaption", *FAILURE_PROPS)}
        missing = [k for k, v in values.items() if not v]
        if missing:
            raise ValueError(f"A failed passage needs: {missing}")
        if values["failureKind"] not in FAILURE_KINDS:
            raise ValueError(
                f"Invalid failureKind {values['failureKind']!r}. Must be one of: "
                f"{list(FAILURE_KINDS)}"
            )
        passage_id = get_unique_vertex_id_by_caption(
            g, values.pop("passageCaption"), "receptionPassage"
        )
        out[passage_id] = values
    return out


def _add_failed_on(
    g: GraphTraversalSource, run_id: int, failed: dict[int, dict[str, str]]
) -> None:
    """One `failedOn` edge per passage and run: a repeated one replaces the earlier."""
    for passage_id, props in failed.items():
        g.V(run_id).outE(FAILED_ON_EDGE).where(__.inV().hasId(passage_id)).drop().iterate()
        t = (
            g.V(run_id).as_("a").V(passage_id).as_("b")
            .add_e(FAILED_ON_EDGE).from_("a").to("b")
        )
        for k, v in props.items():
            t = t.property(k, v)
        t.iterate()


def read_reception_passage_analysis_run(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """A run with `analyses`: caption and passage of each, ordered by caption; and
    `failedOn`: the passages it failed on, with the properties of the edge."""
    run = get_vertex_by_id(g, id)
    rows = (
        g.V(id).out(RUN_EDGE).has("type", ANALYSIS_LABEL)
        .project("caption", "passageCaption")
        .by(__.coalesce(__.values("caption"), __.constant("")))
        .by(__.coalesce(__.out(ANALYSIS_EDGE).values("caption"), __.constant("")))
        .toList()
    )
    run["analyses"] = sorted(rows, key=lambda r: r["caption"])
    run["analysisCount"] = len(rows)
    failed = (
        g.V(id).outE(FAILED_ON_EDGE)
        .project("passageCaption", *FAILURE_PROPS)
        .by(__.coalesce(__.inV().values("caption"), __.constant("")))
        .by(__.coalesce(__.values("failureKind"), __.constant("")))
        .by(__.coalesce(__.values("failureReason"), __.constant("")))
        .toList()
    )
    run["failedOn"] = sorted(failed, key=lambda r: r["passageCaption"])
    run["failedOnCount"] = len(failed)
    return run


def create_reception_passage_analysis_run(
    g: GraphTraversalSource,
    caption: str | None = None,
    started_at: str | None = None,
    properties: dict[str, Any] | None = None,
    analysis_captions: list[str] | None = None,
    failed_passages: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a run, optionally taking in analyses that exist already."""
    moment = rc.normalize_moment(started_at, "startedAt")
    extras = _normalize_run_extras(properties or {})
    analysis_ids = _resolve_run_analyses(g, analysis_captions or [])
    failed = _resolve_failed(g, failed_passages or [])
    props = {"caption": (caption or "").strip() or f"Analysis run {moment}", "startedAt": moment}
    props.update({k: v for k, v in extras.items() if v is not None})

    new_id = int(create_vertex(g, RUN_LABEL, props)["created"]["internal_id"])
    for analysis_id in analysis_ids:
        create_edge(g, RUN_EDGE, new_id, analysis_id)
    _add_failed_on(g, new_id, failed)
    return read_reception_passage_analysis_run(g, new_id)


def update_reception_passage_analysis_run(
    g: GraphTraversalSource,
    caption: str,
    properties: dict[str, Any] | None = None,
    new_caption: str | None = None,
    started_at: str | None = None,
    add_analysis_captions: list[str] | None = None,
    add_failed_passages: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Change some properties of a run (None or "" clears one) and add analyses."""
    id = get_unique_vertex_id_by_caption(g, caption, RUN_LABEL)
    changes = _normalize_run_extras(properties or {})
    if started_at:
        changes["startedAt"] = rc.normalize_moment(started_at, "startedAt")
    renamed = (new_caption or "").strip()
    if renamed and renamed != caption:
        if is_vertex_existing_by_caption(g, renamed, RUN_LABEL):
            raise ValueError(f"Vertex already exists: label={RUN_LABEL} caption={renamed}")
        changes["caption"] = renamed
    analysis_ids = _resolve_run_analyses(g, add_analysis_captions or [], id)
    failed = _resolve_failed(g, add_failed_passages or [])
    if not changes and not add_analysis_captions and not failed:
        raise ValueError("Nothing to update")

    sets = validate_and_fix_properties(
        RUN_LABEL, {k: v for k, v in changes.items() if v is not None}, require_required=False
    )
    if sets:
        t = g.V(id)
        for k, v in sets.items():
            t = t.property(k, v)
        t.iterate()
    drops = [k for k, v in changes.items() if v is None]
    if drops:
        g.V(id).properties(*drops).drop().iterate()
    for analysis_id in analysis_ids:
        create_edge(g, RUN_EDGE, id, analysis_id)
    _add_failed_on(g, id, failed)
    return read_reception_passage_analysis_run(g, id)


# --- interpretation build runs ----------------------------------------------------------

INTERPRETATION_RUN_LABEL = "interpretationBuildRun"
# edge -> (the type of vertex it goes to, its list and its count in a read run)
INTERPRETATION_RUN_EDGES: dict[str, tuple[str, str, str]] = {
    "refersTo": ("interpretation", "interpretations", "interpretationCount"),
    ANALYSIS_EDGE: (ANALYSIS_LABEL, "analyses", "analysisCount"),
}
INTERPRETATION_RUN_EXTRA_PROPS = tuple(sorted(ALLOWED_PROPS[INTERPRETATION_RUN_LABEL] - {"caption", "startedAt"}))
_INTERPRETATION_RUN_COUNTS = (
    "meaningsSelected", "meaningsPlaced", "meaningsWithdrawn", "callsMade",
    "interpretationsCreated", "interpretationsExtended", "personsCreated", *rc.TOKEN_FIELDS,
)


def _normalize_interpretation_run_extras(properties: dict[str, Any]) -> dict[str, Any]:
    """The properties of an interpretation build run -> stored values; None or "" clears one."""
    unknown = set(properties) - set(INTERPRETATION_RUN_EXTRA_PROPS)
    if unknown:
        raise ValueError(
            f"Unknown run properties: {sorted(unknown)}. Allowed: {list(INTERPRETATION_RUN_EXTRA_PROPS)}"
        )
    out: dict[str, Any] = {}
    for key, raw in properties.items():
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            out[key] = None
        elif key in _INTERPRETATION_RUN_COUNTS:
            out[key] = rc.normalize_token_count(raw, key)
        elif key == "durationSeconds":
            out[key] = rc.normalize_duration_seconds(raw)
        elif key == "costUsd":
            out[key] = rc.normalize_cost_usd(raw)
        elif key == "finishedAt":
            out[key] = rc.normalize_moment(raw, key)
        elif key == "analyst":
            out[key] = rc.normalize_analyst(raw)
        elif key == "runStatus":
            if raw not in RUN_STATUSES:
                raise ValueError(f"Invalid runStatus {raw!r}. Must be one of: {list(RUN_STATUSES)}")
            out[key] = raw
        else:
            out[key] = str(raw).strip()
    return out


def _resolve_interpretation_run_links(
    g: GraphTraversalSource, links: dict[str, list[str] | None]
) -> list[tuple[str, int]]:
    """[(edge, target id)] for the captions of each edge, all found before anything is written."""
    out = []
    for edge, captions in links.items():
        if edge not in INTERPRETATION_RUN_EDGES:
            raise ValueError(f"Unknown edge of an interpretation build run: {edge}")
        for caption in dict.fromkeys(captions or []):
            out.append((edge, get_unique_vertex_id_by_caption(g, caption, INTERPRETATION_RUN_EDGES[edge][0])))
    return out


def _add_interpretation_run_links(g: GraphTraversalSource, run_id: int, links: list[tuple[str, int]]) -> None:
    """One edge per run, edge label and target: a repeated one is left as it is."""
    for edge, target_id in links:
        # count, not hasNext: an Edge object would not deserialize (DataType.custom)
        if not g.V(run_id).outE(edge).where(__.inV().hasId(target_id)).count().next():
            create_edge(g, edge, run_id, target_id)


def read_interpretation_build_run(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """A run with `interpretations` (it refers to) and `analyses` (it analyzes), sorted captions,
    and `interpretationCount` / `analysisCount`."""
    run = get_vertex_by_id(g, id)
    for edge, (label, key, count) in INTERPRETATION_RUN_EDGES.items():
        captions = (
            g.V(id).out(edge).has("type", label)
            .coalesce(__.values("caption"), __.constant("")).toList()
        )
        run[key] = sorted(captions)
        run[count] = len(captions)
    return run


def create_interpretation_build_run(
    g: GraphTraversalSource,
    caption: str | None = None,
    started_at: str | None = None,
    properties: dict[str, Any] | None = None,
    links: dict[str, list[str] | None] | None = None,
) -> dict[str, Any]:
    """Create an interpretation build run, optionally linked to interpretations and analyses that exist."""
    moment = rc.normalize_moment(started_at, "startedAt")
    extras = _normalize_interpretation_run_extras(properties or {})
    resolved = _resolve_interpretation_run_links(g, links or {})
    caption = (caption or "").strip() or f"Interpretation build run {moment}"
    if is_vertex_existing_by_caption(g, caption, INTERPRETATION_RUN_LABEL):
        raise ValueError(f"Vertex already exists: label={INTERPRETATION_RUN_LABEL} caption={caption}")
    props = {"caption": caption, "startedAt": moment}
    props.update({k: v for k, v in extras.items() if v is not None})

    new_id = int(create_vertex(g, INTERPRETATION_RUN_LABEL, props)["created"]["internal_id"])
    _add_interpretation_run_links(g, new_id, resolved)
    return read_interpretation_build_run(g, new_id)


def update_interpretation_build_run(
    g: GraphTraversalSource,
    caption: str,
    properties: dict[str, Any] | None = None,
    new_caption: str | None = None,
    started_at: str | None = None,
    add_links: dict[str, list[str] | None] | None = None,
) -> dict[str, Any]:
    """Change some properties of an interpretation build run (None or "" clears one) and add links."""
    id = get_unique_vertex_id_by_caption(g, caption, INTERPRETATION_RUN_LABEL)
    changes = _normalize_interpretation_run_extras(properties or {})
    if started_at:
        changes["startedAt"] = rc.normalize_moment(started_at, "startedAt")
    renamed = (new_caption or "").strip()
    if renamed and renamed != caption:
        if is_vertex_existing_by_caption(g, renamed, INTERPRETATION_RUN_LABEL):
            raise ValueError(f"Vertex already exists: label={INTERPRETATION_RUN_LABEL} caption={renamed}")
        changes["caption"] = renamed
    resolved = _resolve_interpretation_run_links(g, add_links or {})
    if not changes and not resolved:
        raise ValueError("Nothing to update")

    sets = validate_and_fix_properties(
        INTERPRETATION_RUN_LABEL, {k: v for k, v in changes.items() if v is not None}, require_required=False
    )
    if sets:
        t = g.V(id)
        for k, v in sets.items():
            t = t.property(k, v)
        t.iterate()
    drops = [k for k, v in changes.items() if v is None]
    if drops:
        g.V(id).properties(*drops).drop().iterate()
    _add_interpretation_run_links(g, id, resolved)
    return read_interpretation_build_run(g, id)


def list_interpretation_build_runs(
    g: GraphTraversalSource, offset: int = 0, limit: int = 50
) -> dict[str, Any]:
    """Interpretation build runs, newest first, each with the counts of its edges."""
    if offset < 0:
        raise ValueError(f"offset must be >= 0, got {offset}")
    if limit <= 0:
        raise ValueError(f"limit must be > 0, got {limit}")

    total = int(g.V().has("type", INTERPRETATION_RUN_LABEL).count().next())
    rows = (
        g.V().has("type", INTERPRETATION_RUN_LABEL)
        .order()
        .by(__.coalesce(__.values("startedAt"), __.constant("")), Order.desc)
        .by(T.id, Order.asc)
        .range_(offset, offset + limit)
        .project("properties", "interpretationCount", "analysisCount")
        .by(__.valueMap(True))
        .by(__.out("refersTo").has("type", "interpretation").count())
        .by(__.out(ANALYSIS_EDGE).has("type", ANALYSIS_LABEL).count())
        .toList()
    )
    runs = [
        {
            **flatten_value_map(row["properties"]),
            "interpretationCount": int(row["interpretationCount"]),
            "analysisCount": int(row["analysisCount"]),
        }
        for row in rows
    ]
    return {"total": total, "offset": offset, "limit": limit, "runs": runs}


def list_reception_passage_analysis_runs(
    g: GraphTraversalSource, offset: int = 0, limit: int = 50
) -> dict[str, Any]:
    """Runs, newest first, each with `analysisCount`."""
    if offset < 0:
        raise ValueError(f"offset must be >= 0, got {offset}")
    if limit <= 0:
        raise ValueError(f"limit must be > 0, got {limit}")

    total = int(g.V().has("type", RUN_LABEL).count().next())
    rows = (
        g.V().has("type", RUN_LABEL)
        .order()
        .by(__.coalesce(__.values("startedAt"), __.constant("")), Order.desc)
        .by(T.id, Order.asc)
        .range_(offset, offset + limit)
        .project("properties", "analysisCount", "failedOnCount")
        .by(__.valueMap(True))
        .by(__.out(RUN_EDGE).has("type", ANALYSIS_LABEL).count())
        .by(__.outE(FAILED_ON_EDGE).count())
        .toList()
    )
    runs = [
        {
            **flatten_value_map(row["properties"]),
            "analysisCount": int(row["analysisCount"]),
            "failedOnCount": int(row["failedOnCount"]),
        }
        for row in rows
    ]
    return {"total": total, "offset": offset, "limit": limit, "runs": runs}


# --- editing edges: merge, move, delete in batches ------------------------------

# The vertex types that can be merged into one of their own.
MERGEABLE_LABELS = ("notion", "interpretation", "notionGroup")


def _vertex_edges(g: GraphTraversalSource, id: int) -> list[dict[str, Any]]:
    """Every edge of a vertex: `direction` ("out" / "in"), `label`, the vertex at the
    other end (`other`, `otherType`, `otherCaption`) and the edge's `properties`.

    Edges themselves are never fetched: they do not deserialize (DataType.custom).
    """
    edges = []
    for direction in ("out", "in"):
        t = g.V(id).outE() if direction == "out" else g.V(id).inE()
        end = __.inV if direction == "out" else __.outV
        rows = (
            t.project("label", "other", "otherType", "otherCaption", "properties")
            .by(__.label())
            .by(end().id_())
            .by(__.coalesce(end().values("type"), end().label()))
            .by(__.coalesce(end().values("caption"), __.constant("")))
            .by(__.valueMap())
            .toList()
        )
        edges.extend({**row, "direction": direction} for row in rows)
    return edges


def _edge_key(edge: dict[str, Any]) -> tuple:
    """What makes two edges of a vertex the same one: direction, label, other end and
    properties (a run's edges to one notion differ by `role` only, and each says something),
    except `reason`: the same interpretation supporting two notions for different reasons is
    one edge once they are merged, and the target's reason stays."""
    props = tuple(sorted((str(k), str(v)) for k, v in edge["properties"].items() if k != "reason"))
    return edge["direction"], edge["label"], edge["other"], props


def _edge_view(edge: dict[str, Any]) -> dict[str, Any]:
    """An edge as it reads from the vertex: incoming ones under their inverse names."""
    name = edge["label"]
    if edge["direction"] == "in":
        name = direct_reverse_mapping.get(name, read_only_reverse_mapping.get(name, name))
    view = {"relationship": name, "otherCaption": edge["otherCaption"]}
    if edge["properties"]:
        view["properties"] = {str(k): v for k, v in edge["properties"].items()}
    return view


def _attach_edge(g: GraphTraversalSource, vertex_id: int, edge: dict[str, Any]) -> None:
    """Give a vertex an edge like `edge` (taken from another vertex), properties included."""
    source, target = (
        (vertex_id, edge["other"]) if edge["direction"] == "out" else (edge["other"], vertex_id)
    )
    t = g.V(source).as_("a").V(target).as_("b").add_e(edge["label"]).from_("a").to("b")
    for k, v in edge["properties"].items():
        t = t.property(str(k), v)
    t.iterate()


def _journal_moved(
    journal: Journal | None, edge: dict[str, Any], from_vertex: dict[str, Any],
    to_vertex: dict[str, Any] | None,
) -> None:
    """Note an edge of `from_vertex` (as `_vertex_edges` gives it) taken away from it and, unless
    `to_vertex` is None, given to `to_vertex`: at the vertices and at the other end."""
    if journal is None:
        return
    other = {"internal_id": edge["other"], "label": edge["otherType"], "caption": edge["otherCaption"]}
    reason = edge["properties"].get("reason")
    for sign, vertex in (("-", from_vertex), ("+", to_vertex)):
        if vertex is None:
            continue
        ends = (vertex, other) if edge["direction"] == "out" else (other, vertex)
        journal_edge(journal, sign, edge["label"], *ends, reason=reason if sign == "+" else None)


def merge_vertices(
    g: GraphTraversalSource,
    label: str,
    target_caption: str,
    source_captions: list[str],
    description: str | None = None,
    journal: Journal | None = None,
) -> dict[str, Any]:
    """Move every edge of the source vertices to the target, then delete the sources.

    Skipped, and listed in `edgesSkipped`: an edge the target already has (same
    direction, label, other end and properties), an edge between the merged vertices,
    and a second notion group for a notion or notionGroup (the target keeps its own;
    one without a group takes the first source's).

    Not one transaction: the sources are deleted only after all their edges have been
    copied, so a call that failed half-way loses nothing and can be repeated.
    """
    label = normalize_label(label)
    if label not in MERGEABLE_LABELS:
        raise ValueError(f"Cannot merge {label}. Allowed: {list(MERGEABLE_LABELS)}")
    captions = list(dict.fromkeys(source_captions or []))
    if not captions:
        raise ValueError("No source vertices to merge")
    if target_caption in captions:
        raise ValueError(f"The target is among the sources: {target_caption}")
    target_id = get_unique_vertex_id_by_caption(g, target_caption, label)
    source_ids = [get_unique_vertex_id_by_caption(g, c, label) for c in captions]
    merged = {target_id, *source_ids}
    target = {"internal_id": target_id, "label": label, "caption": target_caption}

    def is_group_edge(edge: dict[str, Any]) -> bool:
        return (
            label in ("notion", "notionGroup") and edge["direction"] == "in"
            and edge["label"] == "contains" and edge["otherType"] == "notionGroup"
        )

    own = _vertex_edges(g, target_id)
    have = {_edge_key(e) for e in own}
    grouped = any(is_group_edge(e) and e["other"] not in merged for e in own)

    moved: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for source_id, source_caption in zip(source_ids, captions):
        for edge in _vertex_edges(g, source_id):
            source = {"internal_id": source_id, "label": label, "caption": source_caption}
            if edge["other"] in merged:
                reason = "between the merged vertices"
            elif _edge_key(edge) in have:
                reason = "the target has it"
                _journal_moved(journal, edge, source, None)
            elif is_group_edge(edge) and grouped:
                reason = "the target is in a group already"
                _journal_moved(journal, edge, source, None)
            else:
                _attach_edge(g, target_id, edge)
                have.add(_edge_key(edge))
                grouped = grouped or is_group_edge(edge)
                moved.append({"from": source_caption, **_edge_view(edge)})
                _journal_moved(journal, edge, source, target)
                continue
            skipped.append({"from": source_caption, **_edge_view(edge), "reason": reason})

    if description is not None:
        if journal is not None and get_vertex_by_id(g, target_id).get("description") != description:
            journal.field(target_id, label, "description")
        g.V(target_id).property("description", description).iterate()
    if journal is not None:
        logs = [g.V(i).coalesce(__.values("correctionLog"), __.constant("")).next() for i in source_ids]
        journal.field(target_id, label, "merged")
        journal.note(target_id, label, [line for c, log in zip(captions, logs)
                                        for line in quote_journal(c, log)])
    for source_id in source_ids:
        g.V(source_id).drop().iterate()

    out: dict[str, Any] = {
        "merged": True,
        "label": label,
        "target": target_caption,
        "deleted": captions,
        "edgesMoved": moved,
        "edgesSkipped": skipped,
    }
    if journal is not None:
        out["corrections"] = journal.write(g)
    return out


def move_relationships(
    g: GraphTraversalSource,
    source_caption: str,
    target_caption: str,
    relationships: list[dict[str, str]],
    journal: Journal | None = None,
) -> dict[str, Any]:
    """Move the given edges from one vertex to another, properties included.
    With a `journal`, as a correction of both vertices and of the other ends.

    Each item is `{relationship, otherCaption}`, the relationship named as it reads
    from the source vertex (`isSupportedBy` outgoing, `isReferredBy` incoming, ...).
    All edges of that name to that vertex move; one the target has already is just
    dropped from the source. Everything is checked before anything is written.
    """
    source = get_unique_vertex_by_caption(g, source_caption)
    target = get_unique_vertex_by_caption(g, target_caption)
    source_id, target_id = source["internal_id"], target["internal_id"]
    if source_id == target_id:
        raise ValueError("Source and target are the same vertex")
    if not relationships:
        raise ValueError("No relationships to move")

    incoming = {v: k for k, v in {**direct_reverse_mapping, **read_only_reverse_mapping}.items()}
    edges = _vertex_edges(g, source_id)
    picked: dict[tuple[str, str, int], list[dict[str, Any]]] = {}
    for item in relationships:
        unknown = set(item) - {"relationship", "otherCaption"}
        if unknown or not item.get("relationship") or not item.get("otherCaption"):
            raise ValueError(f"Each item needs exactly relationship and otherCaption, got {item}")
        name = item["relationship"]
        if name in incoming:
            direction, label = "in", incoming[name]
        else:
            direction, label = "out", normalize_edge_label(name)
        refuse_protected_edge(label)
        other_id = get_unique_vertex_by_caption(g, item["otherCaption"])["internal_id"]
        if other_id == target_id:
            raise ValueError(f"Would link the target to itself: {name} {item['otherCaption']}")
        matching = [
            e for e in edges
            if (e["direction"], e["label"], e["other"]) == (direction, label, other_id)
        ]
        if not matching:
            raise ValueError(f"{source_caption} has no edge {name} {item['otherCaption']}")
        picked[(direction, label, other_id)] = matching

    have = {_edge_key(e) for e in _vertex_edges(g, target_id)}
    moved: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for (direction, label, other_id), matching in picked.items():
        for edge in matching:
            if _edge_key(edge) in have:
                skipped.append({**_edge_view(edge), "reason": "the target has it"})
                _journal_moved(journal, edge, source, None)
                continue
            _attach_edge(g, target_id, edge)
            have.add(_edge_key(edge))
            moved.append(_edge_view(edge))
            _journal_moved(journal, edge, source, target)
        t = g.V(source_id).outE(label) if direction == "out" else g.V(source_id).inE(label)
        end = __.inV() if direction == "out" else __.outV()
        t.where(end.hasId(other_id)).drop().iterate()

    out: dict[str, Any] = {
        "source": source_caption,
        "target": target_caption,
        "edgesMoved": moved,
        "edgesSkipped": skipped,
    }
    if journal is not None:
        out["corrections"] = journal.write(g)
    return out


def delete_relationships(
    g: GraphTraversalSource, relationships: list[dict[str, str]], journal: Journal | None = None,
) -> list[dict[str, Any]]:
    """Delete all edges of each `{relationship, sourceCaption, targetCaption}`.
    Every caption is found before anything is deleted; an edge that is not there
    counts as 0 deleted. With a `journal`, the deletions are journaled as a correction."""
    resolved = []
    for item in relationships:
        missing = {"relationship", "sourceCaption", "targetCaption"} - set(item)
        if missing:
            raise ValueError(f"A relationship needs: {sorted(missing)}")
        refuse_protected_edge(normalize_edge_label(item["relationship"]))
        resolved.append((
            item,
            normalize_edge_label(item["relationship"]),
            get_unique_vertex_by_caption(g, item["sourceCaption"]),
            get_unique_vertex_by_caption(g, item["targetCaption"]),
        ))
    out = []
    for item, label, source, target in resolved:
        source_id, target_id = source["internal_id"], target["internal_id"]
        def edges() -> Any:
            return g.V(source_id).outE(label).where(__.inV().hasId(target_id))
        count = int(edges().count().next())
        if count:
            edges().drop().iterate()
            journal_edge(journal, "-", label, source, target)
        out.append({
            "relationship": label,
            "sourceCaption": item["sourceCaption"],
            "targetCaption": item["targetCaption"],
            "deleted_edges": count,
        })
    if journal is not None:
        journal.write(g)
    return out


# --- listing notions and interpretations -----------------------------------------------

NOTION_RUN_LABEL = "notionBuildRun"


def _created_by_run() -> Any:
    """Matches a notion (or group) some notionBuildRun created."""
    return __.inE("refersTo").has("role", "created").outV().has("type", NOTION_RUN_LABEL)


def list_notions(
    g: GraphTraversalSource,
    created_by_run: bool | None = None,
    include_description: bool = False,
    include_group: bool = False,
    include_counts: bool = False,
    include_runs: bool = False,
    search_text: str | None = None,
    offset: int = 0,
    limit: int = 5000,
) -> dict[str, Any]:
    """Notions ordered by caption, with what is asked for about each.

    `created_by_run=True` keeps the notions a notionBuildRun created (those the
    script may change), False the others (made by hand).
    """
    if offset < 0:
        raise ValueError(f"offset must be >= 0, got {offset}")
    if limit <= 0:
        raise ValueError(f"limit must be > 0, got {limit}")

    def matches() -> Any:
        t = g.V().has("type", "notion")
        if search_text:
            t = t.has("caption", TextP.containing(search_text))
        if created_by_run is True:
            t = t.where(_created_by_run())
        elif created_by_run is False:
            t = t.not_(_created_by_run())
        return t

    columns: dict[str, Any] = {
        "internal_id": __.id_(),
        "caption": __.coalesce(__.values("caption"), __.constant("")),
    }
    if include_description:
        columns["description"] = __.coalesce(__.values("description"), __.constant(""))
    if include_group:
        columns["groups"] = (
            __.in_("contains").has("type", "notionGroup")
            .coalesce(__.values("caption"), __.constant("")).fold()
        )
        columns["referencedBy"] = (
            __.inE("refersTo").where(__.outV().has("type", "notionGroup"))
            .project("caption", "reason")
            .by(__.outV().coalesce(__.values("caption"), __.constant("")))
            .by(__.coalesce(__.values("reason"), __.constant("")))
            .fold()
        )
    if include_counts:
        for key, edge in (("supportingCount", "isSupportedBy"), ("challengingCount", "isChallengedBy")):
            columns[key] = __.out(edge).has("type", "interpretation").dedup().count()
    if include_runs:
        columns["runs"] = (
            __.inE("refersTo").where(__.outV().has("type", NOTION_RUN_LABEL))
            .project("caption", "role")
            .by(__.outV().coalesce(__.values("caption"), __.constant("")))
            .by(__.coalesce(__.values("role"), __.constant("")))
            .fold()
        )

    total = int(matches().count().next())
    t = (
        matches().order()
        .by(__.coalesce(__.values("caption"), __.constant("")), Order.asc)
        .by(T.id, Order.asc)
        .range_(offset, offset + limit)
        .project(*columns)
    )
    for column in columns.values():
        t = t.by(column)
    return {"total": total, "offset": offset, "limit": limit, "notions": t.toList()}


def list_interpretations(
    g: GraphTraversalSource,
    search_text: str | None = None,
    limit: int = 100,
    offset: int = 0,
    with_notion_build_run: bool | None = None,
    start_verse_caption: str | None = None,
    end_verse_caption: str | None = None,
    include_verse_groups: bool = True,
    include_notion_analyses: bool = False,
) -> list[dict[str, Any]]:
    """Interpretations in the order of the verses they interpret (then by caption),
    each with its properties and `verses`, the captions of those verses or groups.

    `with_notion_build_run=False` keeps those no notionBuildRun has analyzed.
    `include_notion_analyses` adds `notionAnalyses`: the runs that analyzed it, newest first,
    each {run, startedAt, hash} (the hash the run stored on its `analyzes` edge, "" if none).
    """
    if offset < 0:
        raise ValueError(f"offset must be >= 0, got {offset}")
    if limit <= 0:
        raise ValueError(f"limit must be > 0, got {limit}")
    if end_verse_caption and not start_verse_caption:
        raise ValueError("endVerseCaption needs startVerseCaption")

    if start_verse_caption:
        start, end, _ = _resolve_verse_range(g, start_verse_caption, end_verse_caption)
        t = (
            _verse_range_targets(g, start, end, include_verse_groups)
            .in_("refersTo").has("type", "interpretation").dedup()
        )
    else:
        t = g.V().has("type", "interpretation")
    if search_text:
        t = t.has("caption", TextP.containing(search_text))
    analyzed = __.in_(ANALYSIS_EDGE).has("type", NOTION_RUN_LABEL)
    if with_notion_build_run is True:
        t = t.where(analyzed)
    elif with_notion_build_run is False:
        t = t.not_(analyzed)

    columns = ["properties", "verses"] + (["analyses"] if include_notion_analyses else [])
    t = t.project(*columns)
    rows = (
        t
        .by(__.valueMap(True))
        .by(
            __.out("refersTo").has("type", P.within(["verse", "verseGroup"]))
            .project("caption", "importIndex")
            .by(__.coalesce(__.values("caption"), __.constant("")))
            # a verse group stands where its first verse does
            .by(__.coalesce(
                __.values("importIndex"),
                __.out("contains").values("importIndex").min_(),
                __.constant(-1),
            ))
            .fold()
        )
    )
    if include_notion_analyses:
        rows = rows.by(
            __.inE(ANALYSIS_EDGE).where(__.outV().has("type", NOTION_RUN_LABEL))
            .project("run", "startedAt", "hash")
            .by(__.outV().coalesce(__.values("caption"), __.constant("")))
            .by(__.outV().coalesce(__.values("startedAt"), __.constant("")))
            .by(__.coalesce(__.values("hash"), __.constant("")))
            .fold()
        )
    rows = rows.toList()

    def position(row: dict[str, Any]) -> tuple:
        found = [(int(v["importIndex"]), v["caption"]) for v in row["verses"] if v["importIndex"] >= 0]
        first = min(found)[0] if found else float("inf")
        return first, str(row["properties"].get("caption", ""))

    out = []
    for row in sorted(rows, key=position)[offset:offset + limit]:
        item = flatten_value_map(row["properties"])
        item["verses"] = [v["caption"] for v in sorted(row["verses"], key=lambda v: v["importIndex"])]
        if include_notion_analyses:
            item["notionAnalyses"] = sorted(row["analyses"], key=lambda a: (a["startedAt"], a["run"]), reverse=True)
        out.append(item)
    return out


# --- notion build runs ------------------------------------------------------------------

NOTION_RUN_EXTRA_PROPS = tuple(sorted(ALLOWED_PROPS[NOTION_RUN_LABEL] - {"caption", "startedAt"}))
_NOTION_RUN_COUNTS = (
    "interpretationsSelected", "interpretationsLinked", "interpretationsWithoutNotion",
    "notionsCreated", "notionsLinked", "notionsMerged", "notionsSplit", "notionsRewritten",
    "notionsDeleted", "groupsCreated", "groupsDeleted", "referencesAdded", "referencesRemoved",
    "callsMade", *rc.TOKEN_FIELDS,
)


def _normalize_notion_run_extras(properties: dict[str, Any]) -> dict[str, Any]:
    """The properties of a notion build run -> stored values; None or "" clears one."""
    unknown = set(properties) - set(NOTION_RUN_EXTRA_PROPS)
    if unknown:
        raise ValueError(
            f"Unknown run properties: {sorted(unknown)}. Allowed: {list(NOTION_RUN_EXTRA_PROPS)}"
        )
    out: dict[str, Any] = {}
    for key, raw in properties.items():
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            out[key] = None
        elif key in _NOTION_RUN_COUNTS:
            out[key] = rc.normalize_token_count(raw, key)
        elif key == "durationSeconds":
            out[key] = rc.normalize_duration_seconds(raw)
        elif key == "costUsd":
            out[key] = rc.normalize_cost_usd(raw)
        elif key == "finishedAt":
            out[key] = rc.normalize_moment(raw, key)
        elif key == "analyst":
            out[key] = rc.normalize_analyst(raw)
        elif key == "runStatus":
            if raw not in RUN_STATUSES:
                raise ValueError(f"Invalid runStatus {raw!r}. Must be one of: {list(RUN_STATUSES)}")
            out[key] = raw
        elif key == "mode":
            if raw not in NOTION_BUILD_RUN_MODES:
                raise ValueError(f"Invalid mode {raw!r}. Must be one of: {list(NOTION_BUILD_RUN_MODES)}")
            out[key] = raw
        elif key == "changes":
            try:
                parsed = json.loads(raw) if isinstance(raw, str) else raw
            except json.JSONDecodeError as exc:
                raise ValueError(f"changes must be a JSON object: {exc}") from None
            if not isinstance(parsed, dict):
                raise ValueError(f"changes must be a JSON object, got {raw!r}")
            out[key] = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
        else:
            out[key] = str(raw).strip()
    return out


def _resolve_notion_run_links(
    g: GraphTraversalSource,
    notions: list[dict[str, str]] | None,
    groups: list[dict[str, str]] | None,
    interpretations: list[str | dict[str, str]] | None,
) -> list[tuple[str, int, str | None, str | None]]:
    """[(edge, target id, role, hash)], all checked and found before anything is written.
    An interpretation is a caption, or {caption, hash}: the hash of what the run read (caption and
    description), kept on the `analyzes` edge to tell later whether the interpretation changed."""
    out: list[tuple[str, int, str | None, str | None]] = []
    for label, items in (("notion", notions), ("notionGroup", groups)):
        roles = NOTION_BUILD_RUN_ROLES[label]
        for item in items or []:
            if set(item) != {"caption", "role"}:
                raise ValueError(f"A {label} of a run needs exactly caption and role, got {item}")
            if item["role"] not in roles:
                raise ValueError(f"Invalid role {item['role']!r} of a {label}. Must be one of: {list(roles)}")
            out.append(("refersTo", get_unique_vertex_id_by_caption(g, item["caption"], label), item["role"], None))
    seen: set[str] = set()
    for item in interpretations or []:
        if isinstance(item, str):
            caption, hash_ = item, None
        else:
            if set(item) - {"caption", "hash"} or "caption" not in item:
                raise ValueError(f"An interpretation of a run is a caption or {{caption, hash}}, got {item}")
            caption, hash_ = item["caption"], item.get("hash")
            if hash_ is not None and (not isinstance(hash_, str) or not hash_.strip()):
                raise ValueError(f"hash of {caption!r} must be a non-empty string")
        if caption in seen:
            continue
        seen.add(caption)
        out.append((ANALYSIS_EDGE, get_unique_vertex_id_by_caption(g, caption, "interpretation"), None, hash_))
    return out


def _add_notion_run_links(
    g: GraphTraversalSource, run_id: int, links: list[tuple[str, int, str | None, str | None]]
) -> None:
    """One edge per run, target and role: a repeated one is left as it is, except that a hash
    given for an `analyzes` edge that has none, or another, is stored on it."""
    for edge, target_id, role, hash_ in links:
        def existing():
            t = g.V(run_id).outE(edge).where(__.inV().hasId(target_id))
            return t.has("role", role) if role is not None else t

        if existing().count().next():
            if hash_ is not None and not existing().has("hash", hash_).count().next():
                existing().property("hash", hash_).iterate()
            continue
        t = g.V(run_id).as_("a").V(target_id).as_("b").add_e(edge).from_("a").to("b")
        if role is not None:
            t = t.property("role", role)
        if hash_ is not None:
            t = t.property("hash", hash_)
        t.iterate()


def read_notion_build_run(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """A run with `notions` and `notionGroups` (caption and role of each edge) and
    `interpretations` (those it analyzed), and the count of distinct vertices of each."""
    run = get_vertex_by_id(g, id)
    for label, key, count in (
        ("notion", "notions", "notionCount"),
        ("notionGroup", "notionGroups", "notionGroupCount"),
    ):
        rows = (
            g.V(id).outE("refersTo").where(__.inV().has("type", label))
            .project("caption", "role")
            .by(__.inV().coalesce(__.values("caption"), __.constant("")))
            .by(__.coalesce(__.values("role"), __.constant("")))
            .toList()
        )
        run[key] = sorted(rows, key=lambda r: (r["caption"], r["role"]))
        run[count] = len({r["caption"] for r in rows})
    captions = (
        g.V(id).out(ANALYSIS_EDGE).has("type", "interpretation")
        .coalesce(__.values("caption"), __.constant("")).toList()
    )
    run["interpretations"] = sorted(captions)
    run["interpretationCount"] = len(captions)
    hashes = (
        g.V(id).outE(ANALYSIS_EDGE).has("hash").where(__.inV().has("type", "interpretation"))
        .project("caption", "hash")
        .by(__.inV().coalesce(__.values("caption"), __.constant("")))
        .by(__.values("hash"))
        .toList()
    )
    if hashes:
        run["interpretationHashes"] = {h["caption"]: h["hash"] for h in sorted(hashes, key=lambda h: h["caption"])}
    return run


def create_notion_build_run(
    g: GraphTraversalSource,
    caption: str | None = None,
    started_at: str | None = None,
    properties: dict[str, Any] | None = None,
    notions: list[dict[str, str]] | None = None,
    groups: list[dict[str, str]] | None = None,
    interpretation_captions: list[str | dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Create a notion build run, optionally linked to vertices that exist."""
    moment = rc.normalize_moment(started_at, "startedAt")
    extras = _normalize_notion_run_extras(properties or {})
    links = _resolve_notion_run_links(g, notions, groups, interpretation_captions)
    caption = (caption or "").strip() or f"Notion build run {moment}"
    if is_vertex_existing_by_caption(g, caption, NOTION_RUN_LABEL):
        raise ValueError(f"Vertex already exists: label={NOTION_RUN_LABEL} caption={caption}")
    props = {"caption": caption, "startedAt": moment}
    props.update({k: v for k, v in extras.items() if v is not None})

    new_id = int(create_vertex(g, NOTION_RUN_LABEL, props)["created"]["internal_id"])
    _add_notion_run_links(g, new_id, links)
    return read_notion_build_run(g, new_id)


def update_notion_build_run(
    g: GraphTraversalSource,
    caption: str,
    properties: dict[str, Any] | None = None,
    new_caption: str | None = None,
    started_at: str | None = None,
    add_notions: list[dict[str, str]] | None = None,
    add_groups: list[dict[str, str]] | None = None,
    add_interpretation_captions: list[str | dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Change some properties of a notion build run (None or "" clears one) and add links."""
    id = get_unique_vertex_id_by_caption(g, caption, NOTION_RUN_LABEL)
    changes = _normalize_notion_run_extras(properties or {})
    if started_at:
        changes["startedAt"] = rc.normalize_moment(started_at, "startedAt")
    renamed = (new_caption or "").strip()
    if renamed and renamed != caption:
        if is_vertex_existing_by_caption(g, renamed, NOTION_RUN_LABEL):
            raise ValueError(f"Vertex already exists: label={NOTION_RUN_LABEL} caption={renamed}")
        changes["caption"] = renamed
    links = _resolve_notion_run_links(g, add_notions, add_groups, add_interpretation_captions)
    if not changes and not links:
        raise ValueError("Nothing to update")

    sets = validate_and_fix_properties(
        NOTION_RUN_LABEL, {k: v for k, v in changes.items() if v is not None}, require_required=False
    )
    if sets:
        t = g.V(id)
        for k, v in sets.items():
            t = t.property(k, v)
        t.iterate()
    drops = [k for k, v in changes.items() if v is None]
    if drops:
        g.V(id).properties(*drops).drop().iterate()
    _add_notion_run_links(g, id, links)
    return read_notion_build_run(g, id)


def list_notion_build_runs(g: GraphTraversalSource, offset: int = 0, limit: int = 50) -> dict[str, Any]:
    """Notion build runs, newest first, each with the counts of what it points at."""
    if offset < 0:
        raise ValueError(f"offset must be >= 0, got {offset}")
    if limit <= 0:
        raise ValueError(f"limit must be > 0, got {limit}")

    total = int(g.V().has("type", NOTION_RUN_LABEL).count().next())
    rows = (
        g.V().has("type", NOTION_RUN_LABEL)
        .order()
        .by(__.coalesce(__.values("startedAt"), __.constant("")), Order.desc)
        .by(T.id, Order.asc)
        .range_(offset, offset + limit)
        .project("properties", "notionCount", "notionGroupCount", "interpretationCount")
        .by(__.valueMap(True))
        .by(__.out("refersTo").has("type", "notion").dedup().count())
        .by(__.out("refersTo").has("type", "notionGroup").dedup().count())
        .by(__.out(ANALYSIS_EDGE).has("type", "interpretation").count())
        .toList()
    )
    runs = [
        {
            **flatten_value_map(row["properties"]),
            **{k: int(row[k]) for k in ("notionCount", "notionGroupCount", "interpretationCount")},
        }
        for row in rows
    ]
    return {"total": total, "offset": offset, "limit": limit, "runs": runs}


def set_relationship_reasons(
    g: GraphTraversalSource, items: list[dict[str, str]], journal: Journal | None = None,
) -> dict[str, Any]:
    """Store `reason` on existing edges that may carry one (see check_edge_reason).

    Each item: relationship, sourceCaption, targetCaption, reason (as `create_relationships`).
    Checked all together first: every edge must exist exactly once. Edges that already
    have the same reason are left alone.
    """
    plan = []
    for item in items:
        label = normalize_edge_label(item["relationship"])
        source = get_unique_vertex_by_caption(g, item["sourceCaption"])
        target = get_unique_vertex_by_caption(g, item["targetCaption"])
        reason = check_edge_reason(label, item["reason"], source.get("label"), target.get("label"))

        def edge(src=source["internal_id"], tgt=target["internal_id"], lbl=label):
            # edges are never fetched (they do not deserialize): they are addressed by their ends
            return g.V(src).outE(lbl).where(__.inV().hasId(tgt))

        found = edge().count().next()
        if found != 1:
            raise ValueError(
                f"Expected one {label} edge {item['sourceCaption']} -> {item['targetCaption']}, found {found}"
            )
        plan.append((edge, reason, label, source, target))
    changed = 0
    for edge, reason, label, source, target in plan:
        if edge().has("reason", reason).count().next():
            continue
        old = edge().coalesce(__.values("reason"), __.constant("")).next()
        edge().property("reason", reason).iterate()
        journal_edge(journal, "~", label, source, target, reason, old)
        changed += 1
    out: dict[str, Any] = {"edgesChecked": len(plan), "edgesChanged": changed}
    if journal is not None:
        out["corrections"] = journal.write(g)
    return out


# --- tests ---------------------------------------------------------------------------------
# `test -tests-> <any vertex>`: the result of testing one vertex (theo-research, docs/tests.md).

TEST_LABEL = "test"
TEST_EDGE = "tests"
_TEST_LIST_KEYS = (
    "caption", "createdAt", "tester", "testKind", "method", "note", "targetType", "targetCaption",
    "snapshotHash", "testedFields", "passedFields", "failedFields", "doubtfulFields", "testStatus",
)
_TEST_FIELD_LISTS = {"passed": "passedFields", "failed": "failedFields", "doubtful": "doubtfulFields"}
# Keys of a vertex's value map that are not its properties.
_NOT_PROPERTIES = ("internal_id", "label", "type")


def _one_line(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    value = value.strip()
    if "\n" in value or "\r" in value:
        raise ValueError(f"{name} must be one line, got {value!r}")
    return value


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def vertex_snapshot(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """Everything a vertex holds: its type, caption, properties (the correction journal left out:
    `correctionCount` dates it) and edges, each named as it reads from the vertex, with the other
    end's type and caption and the edge's properties. Other tests' edges to it are not its content."""
    vertex = get_vertex_by_id(g, id)
    props = {k: v for k, v in vertex.items() if k not in _NOT_PROPERTIES and k != "correctionLog"}
    edges = []
    for edge in _vertex_edges(g, id):
        if edge["direction"] == "in" and edge["label"] == TEST_EDGE:
            continue
        view = _edge_view(edge)
        edges.append({
            "relationship": view["relationship"],
            "otherType": edge["otherType"],
            "otherCaption": edge["otherCaption"],
            **({"properties": view["properties"]} if "properties" in view else {}),
        })
    edges.sort(key=lambda e: (e["relationship"], e["otherType"], e["otherCaption"],
                              _canonical_json(e.get("properties", {}))))
    return {"type": vertex.get("type") or vertex.get("label"), "caption": vertex.get("caption", ""),
            "properties": props, "edges": edges}


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    """sha256 of a snapshot's content: what is left once the service part is out (the correction
    journal's fields, the type's service fields such as an analysis's review, and the edges from
    runs and tests), so that a review or a run passing by does not count as a change."""
    label = snapshot["type"]
    service = set(CORRECTION_PROPS) | set(CORRECTION_SERVICE_FIELDS.get(label, ()))
    content = {
        "type": label,
        "properties": {k: v for k, v in snapshot["properties"].items() if k not in service},
        "edges": [e for e in snapshot["edges"] if e["otherType"] not in CORRECTION_SERVICE_ENDS],
    }
    return hashlib.sha256(_canonical_json(content).encode("utf-8")).hexdigest()


def _edge_names() -> set[str]:
    return (set(ALLOWED_EDGE_LABELS) | set(direct_reverse_mapping.values())
            | set(read_only_reverse_mapping.values()))


def _normalize_test_results(results: Any, snapshot: dict[str, Any]) -> list[dict[str, str]]:
    """[{field, verdict, reason}]: each field once; a reason for every failed or doubtful one.
    A field is a property the target's type may have (or has), or `edges:<name>` with the edge
    named as it reads from the target."""
    if not isinstance(results, list) or not results:
        raise ValueError("results must be a non-empty list of {field, verdict, reason}")
    label = snapshot["type"]
    props = set(ALLOWED_PROPS.get(label, ())) | set(CORRECTION_PROPS) | set(snapshot["properties"])
    edge_names = _edge_names()
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for item in results:
        if not isinstance(item, dict) or set(item) - {"field", "verdict", "reason"}:
            raise ValueError(f"A result is {{field, verdict, reason}}, got {item!r}")
        field = _one_line(item.get("field"), "field")
        if field in seen:
            raise ValueError(f"Field {field!r} is given twice")
        seen.add(field)
        if field.startswith("edges:"):
            if field[len("edges:"):] not in edge_names:
                raise ValueError(f"Unknown edge in {field!r}. Known: {sorted(edge_names)}")
        elif field not in props and not (label == ANALYSIS_LABEL and rc.is_dimension_property(field)):
            raise ValueError(f"{label} has no field {field!r}. Fields: {sorted(props)}, or edges:<name>")
        verdict = item.get("verdict")
        if verdict not in TEST_VERDICTS:
            raise ValueError(f"Invalid verdict {verdict!r} of {field!r}. Must be one of: {list(TEST_VERDICTS)}")
        reason = item.get("reason")
        if reason is not None and (not isinstance(reason, str) or not reason.strip()):
            raise ValueError(f"reason of {field!r} must be a non-empty string when given")
        if verdict != "passed" and reason is None:
            raise ValueError(f"A {verdict} field needs a reason: {field!r}")
        out.append({"field": field, "verdict": verdict, **({"reason": reason.strip()} if reason else {})})
    return out


def _test_status(results: list[dict[str, str]]) -> str:
    verdicts = {r["verdict"] for r in results}
    return "failed" if "failed" in verdicts else "doubtful" if "doubtful" in verdicts else "passed"


def _test_target(g: GraphTraversalSource, test_id: int) -> dict[str, Any] | None:
    rows = (
        g.V(test_id).out(TEST_EDGE)
        .project("internal_id", "type", "caption")
        .by(T.id)
        .by(__.coalesce(__.values("type"), __.label()))
        .by(__.coalesce(__.values("caption"), __.constant("")))
        .toList()
    )
    return rows[0] if rows else None


def read_test(g: GraphTraversalSource, id: int) -> dict[str, Any]:
    """A test with its snapshot and results parsed, its live `target` (None once the target is
    deleted) and `targetChanged`: whether the target's content differs from the snapshot now."""
    test = get_vertex_by_id(g, id)
    for key in ("snapshot", "results"):
        if isinstance(test.get(key), str):
            test[key] = json.loads(test[key])
    target = _test_target(g, id)
    test["target"] = target
    test["targetChanged"] = (
        None if target is None else snapshot_hash(vertex_snapshot(g, target["internal_id"])) != test.get("snapshotHash")
    )
    return test


def create_test(
    g: GraphTraversalSource,
    target_type: str,
    target_caption: str,
    test_kind: str,
    tester: str,
    results: Any,
    method: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Test a vertex: snapshot it as it is now, keep the results, link `test -tests-> target`."""
    label = normalize_label(target_type)
    target_id = get_unique_vertex_id_by_caption(g, target_caption, label)
    kind = _one_line(test_kind, "testKind")
    actor = check_actor(tester, "tester")
    snapshot = vertex_snapshot(g, target_id)
    normalized = _normalize_test_results(results, snapshot)

    created_at = now()
    caption = f"{target_caption} · {kind} @ {created_at}"
    if is_vertex_existing_by_caption(g, caption, TEST_LABEL):
        raise ValueError(f"Vertex already exists: label={TEST_LABEL} caption={caption}")
    props: dict[str, Any] = {
        "caption": caption,
        "tester": actor,
        "testKind": kind,
        "targetType": label,
        "targetCaption": target_caption,
        "snapshot": _canonical_json(snapshot),
        "snapshotHash": snapshot_hash(snapshot),
        "results": json.dumps(normalized, ensure_ascii=False, separators=(",", ":")),
        "testedFields": ", ".join(r["field"] for r in normalized),
        "testStatus": _test_status(normalized),
    }
    for verdict, key in _TEST_FIELD_LISTS.items():
        fields = [r["field"] for r in normalized if r["verdict"] == verdict]
        if fields:
            props[key] = ", ".join(fields)
    for key, value in (("method", method), ("note", note)):
        if value is not None and str(value).strip():
            props[key] = str(value).strip()
    props = validate_and_fix_properties(TEST_LABEL, props, require_required=True)
    props["createdAt"] = created_at

    t = g.addV(TEST_LABEL).property("type", TEST_LABEL)
    for k, v in props.items():
        t = t.property(k, v)
    new_id = t.id_().next()
    g.V(new_id).as_("a").V(target_id).as_("b").add_e(TEST_EDGE).from_("a").to("b").iterate()
    return read_test(g, new_id)


def list_tests(
    g: GraphTraversalSource,
    target_type: str | None = None,
    target_caption: str | None = None,
    test_kind: str | None = None,
    tester: str | None = None,
    test_status: str | None = None,
    field: str | None = None,
    verdict: str | None = None,
    since: str | None = None,
    orphaned: bool | None = None,
    offset: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    """Tests, newest first, without snapshots and results. `target_caption` matches the target's
    caption now or the one it had when tested (orphans too); `field` keeps the tests that tested
    it, with `verdict` those that gave it that verdict."""
    if offset < 0:
        raise ValueError(f"offset must be >= 0, got {offset}")
    if limit <= 0:
        raise ValueError(f"limit must be > 0, got {limit}")
    if test_status is not None and test_status not in TEST_VERDICTS:
        raise ValueError(f"Invalid testStatus {test_status!r}. Must be one of: {list(TEST_VERDICTS)}")
    if verdict is not None:
        if verdict not in TEST_VERDICTS:
            raise ValueError(f"Invalid verdict {verdict!r}. Must be one of: {list(TEST_VERDICTS)}")
        if field is None:
            raise ValueError("verdict goes with field")

    t = g.V().has("type", TEST_LABEL)
    if target_type:
        t = t.has("targetType", normalize_label(target_type))
    if target_caption:
        t = t.or_(__.has("targetCaption", target_caption), __.out(TEST_EDGE).has("caption", target_caption))
    if test_kind:
        t = t.has("testKind", test_kind.strip())
    if tester:
        t = t.has("tester", tester.strip())
    if test_status:
        t = t.has("testStatus", test_status)
    if since:
        t = t.has("createdAt", P.gte(rc.normalize_moment(since, "since")))
    if orphaned is True:
        t = t.not_(__.out(TEST_EDGE))
    elif orphaned is False:
        t = t.where(__.out(TEST_EDGE))

    rows = (
        t.order()
        .by(__.coalesce(__.values("createdAt"), __.constant("")), Order.desc)
        .by(T.id, Order.asc)
        .project("properties", "target")
        .by(__.valueMap(*_TEST_LIST_KEYS))
        .by(__.out(TEST_EDGE).coalesce(__.values("caption"), __.constant("")).fold())
        .toList()
    )
    tests = []
    for row in rows:
        item = flatten_value_map(row["properties"])
        if field is not None:
            key = _TEST_FIELD_LISTS[verdict] if verdict else "testedFields"
            if field not in (item.get(key) or "").split(", "):
                continue
        item["target"] = row["target"][0] if row["target"] else None
        tests.append(item)
    return {"total": len(tests), "offset": offset, "limit": limit, "tests": tests[offset:offset + limit]}
