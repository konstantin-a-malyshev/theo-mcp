from __future__ import annotations

from typing import Any
import time

import traceback

from gremlin_python.process.graph_traversal import __
from gremlin_python.process.traversal import T, Order
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.session import ServerSession
from mcp.server.fastmcp.exceptions import ToolError
from ..gremlin_client import AppContext, get_g
from ..gremlin_helpers import (
    build_notion_groups_tree,
    create_vertex_and_connect_by_captions,
    filter_direct_relationships,
    filter_backward_relationships,
    get_vertices_by_captions,
    reverse_backward_relationship_keys,
    read_vertex_with_edges,
    read_reception_passage_with_work,
    delete_vertex_by_id,
    get_unique_vertex_by_caption,
    get_unique_vertex_id_by_caption,
    create_edge,
    set_relationship_reasons as set_reasons,
    search_vertices,
    flatten_value_map,
    update_vertex_properties_by_caption,
    validate_quotation_status,
    ANALYSIS_LABEL,
    create_reception_passage_analysis as create_analysis,
    read_reception_passage_analysis,
    update_reception_passage_analysis as update_analysis,
)
from .. import reception_classification as rc
from ..validation import normalize_edge_label, normalize_label, validate_and_fix_properties
from ..corrections import journal_for
from theo_mcp_server import gremlin_helpers


def register_graph_tools(mcp: FastMCP) -> None:

    @mcp.tool()
    def create_notion(ctx: Context[ServerSession, AppContext], caption: str, description: str | None = None, relationships: dict[str, list[str]] | None = None, reasons: dict[str, str] | None = None, createdBy: str | None = None, analyst: str | None = None) -> dict[str, Any]:
        """
            Create a notion vertex.

            `description` is optional: what the notion claims, and where it ends (what it includes
            and what it does not), so that one can decide whether a new thought belongs to it.
            Change it later with `update_notion`.

            The following relationships can be specified in the `relationships` parameter:
            - isSupportedBy
            - supports
            - isChallengedBy
            - challenges
            - refersTo
            - isReferredBy
            - contains
            - isContainedIn

            Each relationship should map to a list of captions of existing notions, interpretations, verses, notionGroups, scholarlyWorks, verseGroups, persons, or receptionPassageAnalyses.
            A notion is an idea not bound to a verse: it `isSupportedBy` / `isChallengedBy` the interpretations
            (readings of a verse) it rests on or that go against it.

            `reasons` is optional: the caption of an interpretation -> why it supports / challenges
            this notion (one or two sentences), kept as `reason` on that edge. Only for captions
            under isSupportedBy / supports / isChallengedBy / challenges.

            `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
              claude:<model>; stored with `createdAt`, which the server sets.

            `analyst` — who wrote its text, format as in `create_reception_passage_analysis`.
        """
        try:
            edges_in = filter_backward_relationships(relationships or {})
            edges_in = reverse_backward_relationship_keys(edges_in)
            edges_out = filter_direct_relationships(relationships or {})
            g = get_g(ctx)
            props: dict[str, Any] = {"caption": caption}
            if description is not None:
                props["description"] = description
            if analyst is not None:
                props["analyst"] = analyst
            return create_vertex_and_connect_by_captions(g, "notion", props, edges_out, edges_in, reasons, createdBy)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_notion(ctx: Context[ServerSession, AppContext], caption: str, properties: dict[str, Any], correction: dict[str, str] | None = None) -> dict[str, Any]:
        """
            Update a notion, found by caption.

            Only the properties that are passed are changed: `description` (what the notion claims
            and where it ends), `quotation` and `analyst`. Use `change_caption` to rename a notion, and the
            relationship tools to change its edges.

            `correction` — {by, description}, only when this change fixes an error: it is then
              journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
              theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
              caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            if "caption" in properties:
                raise ValueError("Use change_caption to rename a notion")
            g = get_g(ctx)
            return update_vertex_properties_by_caption(g, "notion", caption, properties, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_interpretation(ctx: Context[ServerSession, AppContext], caption: str, description: str | None = None, relationships: dict[str, list[str]] | None = None, createdBy: str | None = None, analyst: str | None = None) -> dict[str, Any]:
        """
            Create an interpretation: one reading of a verse or a group of verses, what church
            writers read into those words, whoever holds it. Writers who read the verse alike
            share one interpretation. A notion, by contrast, is an idea not bound to a verse.

            Caption: `<verse caption>: <claim>`, without the names of those who hold it
            (theo-research marks the ones it makes with ` (AI)`).
            `description` is optional: `Claim:` / `Includes:` / `Not:` lines, so that one can
            decide whether a new meaning belongs to it. Change it later with `update_interpretation`.

            Relationships (`relationships` maps each to a list of captions of existing vertices):
            - refersTo — the verse or verseGroup it interprets; and a receptionPassageAnalysis
              whose author only reports it, neither holding nor rejecting it
            - isSupportedBy — an analysis whose author holds it (own or accepted); the person
              who holds it
            - isChallengedBy — an analysis whose author rejects it
            - supports / challenges — a notion (an idea) it supports or challenges; the notion's
              own edge is then `isSupportedBy` / `isChallengedBy` the interpretation
            - isReferredBy — e.g. an interpretationBuildRun

            `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
              claude:<model>; stored with `createdAt`, which the server sets.

            `analyst` — who wrote its text, format as in `create_reception_passage_analysis`.
        """
        try:
            edges_in = filter_backward_relationships(relationships or {})
            edges_in = reverse_backward_relationship_keys(edges_in)
            edges_out = filter_direct_relationships(relationships or {})
            g = get_g(ctx)
            props: dict[str, Any] = {"caption": caption}
            if description is not None:
                props["description"] = description
            if analyst is not None:
                props["analyst"] = analyst
            return create_vertex_and_connect_by_captions(g, "interpretation", props, edges_out, edges_in, created_by=createdBy)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_interpretation(ctx: Context[ServerSession, AppContext], caption: str, properties: dict[str, Any], correction: dict[str, str] | None = None) -> dict[str, Any]:
        """
            Update an interpretation, found by caption: only `description` and `analyst` can be passed.
            Use `change_caption` to rename it, and the relationship tools to change its edges.

            `correction` — {by, description}, only when this change fixes an error: it is then
              journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
              theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
              caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            if "caption" in properties:
                raise ValueError("Use change_caption to rename an interpretation")
            g = get_g(ctx)
            return update_vertex_properties_by_caption(g, "interpretation", caption, properties, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_interpretation_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """
        Get an interpretation by caption, with all its relationships: the verse it
        `refersTo`, the analyses and persons that support, challenge or only report it,
        the notions it supports, the runs that made it (`isReferredBy`).
        """
        try:
            g = get_g(ctx)
            return read_vertex_with_edges(g, get_unique_vertex_id_by_caption(g, caption, "interpretation"))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_interpretation_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """Delete an interpretation by caption, with its edges."""
        try:
            g = get_g(ctx)
            return delete_vertex_by_id(g, get_unique_vertex_id_by_caption(g, caption, "interpretation"))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_interpretations(
        ctx: Context[ServerSession, AppContext],
        searchText: str | None = None,
        limit: int = 100,
        offset: int = 0,
        withNotionBuildRun: bool | None = None,
        startVerseCaption: str | None = None,
        endVerseCaption: str | None = None,
        includeVerseGroups: bool = True,
        includeNotionAnalyses: bool = False,
    ) -> list[dict[str, Any]]:
        """
        List interpretations in the order of the verses they interpret, each with its
        `description` and `verses` (the captions of the verses or groups it refers to).

        - searchText — caption substring (case-sensitive); a verse caption followed by a
          colon, e.g. `Jn 1:23:`, gives that verse's interpretations
        - withNotionBuildRun — false: only those no notionBuildRun has analyzed yet (not
          taken into the notions); true: only those some run has
        - startVerseCaption / endVerseCaption — only those of a verse of the range (at most
          1000 verses), directly or, unless includeVerseGroups is false, through a verse group
        - includeNotionAnalyses — add `notionAnalyses` to each: the notion build runs that
          analyzed it, newest first, each {run, startedAt, hash}; hash is the one the run
          stored on its `analyzes` edge ("" if it stored none)
        - offset, limit — the page of the result
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.list_interpretations(
                g, searchText, limit, offset, withNotionBuildRun,
                startVerseCaption, endVerseCaption, includeVerseGroups, includeNotionAnalyses,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_notion_group(ctx: Context[ServerSession, AppContext], caption: str, relationships: dict[str, list[str]] | None = None, description: str | None = None, createdBy: str | None = None) -> dict[str, Any]:
        """
            Create a notion group vertex.

            `description` is optional: what the group gathers, e.g. the question its notions answer.
            Change it later with `update_notion_group`.

            The following relationships can be specified in the `relationships` parameter:
            - isSupportedBy
            - supports
            - isChallengedBy
            - challenges
            - refersTo
            - isReferredBy
            - contains
            - isContainedIn

            Each relationship should map to a list of captions of existing notions, verses, notionGroups, scholarlyWorks, verseGroups, or persons.

            `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
              claude:<model>; stored with `createdAt`, which the server sets.
        """
        try:
            edges_in = filter_backward_relationships(relationships or {})
            edges_in = reverse_backward_relationship_keys(edges_in)
            edges_out = filter_direct_relationships(relationships or {})
            g = get_g(ctx)
            props: dict[str, Any] = {"caption": caption}
            if description is not None:
                props["description"] = description
            return create_vertex_and_connect_by_captions(g, "notionGroup", props, edges_out, edges_in, created_by=createdBy)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_notion_group(ctx: Context[ServerSession, AppContext], caption: str, properties: dict[str, Any], correction: dict[str, str] | None = None) -> dict[str, Any]:
        """
            Update a notion group, found by caption: only `description` can be passed.
            Use `change_caption` to rename it, and the relationship tools to change its edges.

            `correction` — {by, description}, only when this change fixes an error: it is then
              journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
              theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
              caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            if "caption" in properties:
                raise ValueError("Use change_caption to rename a notion group")
            g = get_g(ctx)
            return update_vertex_properties_by_caption(g, "notionGroup", caption, properties, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_notions(
        ctx: Context[ServerSession, AppContext],
        createdByRun: bool | None = None,
        includeDescription: bool = False,
        includeGroup: bool = False,
        includeCounts: bool = False,
        includeRuns: bool = False,
        searchText: str | None = None,
        offset: int = 0,
        limit: int = 5000,
    ) -> dict[str, Any]:
        """
        List notions ordered by caption: the whole catalog in one call.

        - createdByRun — true: only the notions a notionBuildRun created (the machine-made
          ones, which a script may change); false: only the others, made by hand
        - includeDescription — add `description`
        - includeGroup — add `groups`, the captions of the notion groups containing it (one: the
          notion's main group), and `referencedBy`: the groups that only refer to it
          (`notionGroup -refersTo-> notion`, any number), each {caption, reason}
        - includeCounts — add `supportingCount` / `challengingCount`, the interpretations
          it isSupportedBy / isChallengedBy
        - includeRuns — add `runs`: caption of each notionBuildRun referring to it, and the role
        - searchText — caption substring (case-sensitive)
        - offset, limit — the page; `total` counts all matches
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.list_notions(
                g, createdByRun, includeDescription, includeGroup, includeCounts,
                includeRuns, searchText, offset, limit,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def merge_vertices(
        ctx: Context[ServerSession, AppContext],
        type: str,
        targetCaption: str,
        sourceCaptions: list[str],
        description: str | None = None,
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Merge notions, interpretations or notion groups (`type`) into one: every edge of
        each source, incoming and outgoing, with its properties, moves to the target, and
        the sources are DELETED. This cannot be undone.

        Skipped (listed in `edgesSkipped` with the reason): an edge the target already
        has, an edge between the merged vertices, and a second notion group for a notion
        or group (the target stays in its own).

        `description`, if given, replaces the target's. Use `change_caption` to rename it.
        A call that failed half-way can be repeated: sources are deleted last.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.merge_vertices(g, type, targetCaption, sourceCaptions, description, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_notion_groups_tree(ctx: Context[ServerSession, AppContext]) -> dict[str, Any]:
        """Get the whole tree of notion groups with their nested subgroups, but without contained notions."""
        try:
            g = get_g(ctx)
            return build_notion_groups_tree(g, includeNotions=False)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_notions_tree(ctx: Context[ServerSession, AppContext]) -> dict[str, Any]:
        """Get the whole tree of notion groups with their nested subgroup, ending with nested notions."""
        try:
            g = get_g(ctx)
            return build_notion_groups_tree(g, includeNotions=True)
        except Exception:
            raise ToolError(traceback.format_exc())


    @mcp.tool()
    def get_verses_by_captions(ctx: Context[ServerSession, AppContext], captions: list[str]) -> list[dict[str, Any]]:
        """
        Get verses by exact caption matches.

        The verse caption has the format `{book} {chapter}:{verse number}`, e. g. Jn 1:11 or 2Pet 2:13.

        The book is a short abbreviation of a bible book. Here is a complete list of possible book abbreviations:

        - Acts (for Acts),
        - 2Pet (for II Peter),
        - Gal (for Galatians),
        - 1Kgs (for I Kings),
        - Ps (for Psalms),
        - 1Mac (for I Maccabees),
        - Esth (for Esther),
        - Hab (for Habakkuk),
        - Hag (for Haggai),
        - Jdt (for Judith),
        - Bar (for Baruch),
        - Zech (for Zechariah),
        - 1Cor (for I Corinthians),
        - Hos (for Hosea),
        - 1Mac (for III Maccabees),
        - Lk (for Luke),
        - 1Sam (for I Samuel),
        - Judg (for Judges),
        - Eccl (for Ecclesiastes),
        - Jonah (for Jonah),
        - Jn (for John),
        - Mt (for Matthew),
        - Prov (for Proverbs),
        - Lam (for Lamentations),
        - 2Kgs (for II Kings),
        - 1Chr (for I Chronicles),
        - Amos (for Amos),
        - 1Th (for I Thessalonians),
        - Phlm (for Philemon),
        - 2Tim (for II Timothy),
        - Zeph (for Zephaniah),
        - Nah (for Nahum),
        - Joel (for Joel),
        - Rom (for Romans),
        - Gen (for Genesis),
        - Jude (for Jude),
        - 2Cor (for II Corinthians),
        - Heb (for Hebrews),
        - 2Mac (for II Maccabees),
        - Wis (for Wisdom),
        - 2Jn (for II John),
        - Tob (for Tobit),
        - Sir (for Sirach),
        - Deut (for Deuteronomy),
        - Mal (for Malachi),
        - PrMan (for Prayer of Manasses),
        - 2Chr (for II Chronicles),
        - Ezr (for Ezra),
        - Dan (for Daniel),
        - 1Jn (for I John),
        - Ruth (for Ruth),
        - Col (for Colossians),
        - SS (for Song of Solomon),
        - Job (for Job),
        - EpJer (for Epistle of Jeremiah),
        - Mic (for Micah),
        - Jas (for James),
        - Phil (for Philippians),
        - Eph (for Ephesians),
        - 1Tim (for I Timothy),
        - Ex (for Exodus),
        - 3Jn (for III John),
        - Tit (for Titus),
        - Ez (for Ezekiel),
        - Num (for Numbers),
        - Mk (for Mark),
        - 2Th (for II Thessalonians),
        - Obad (for Obadiah),
        - 1Esd (for I Esdras),
        - 2Esd (for II Esdras),
        - 2Sam (for II Samuel),
        - 1Pet (for I Peter),
        - Josh (for Joshua),
        - Lev (for Leviticus),
        - Rev (for Revelation of John),
        - Jer (for Jeremiah),
        - Is (for Isaiah),
        - Neh (for Nehemiah).
        """

        try:
            g = get_g(ctx)
            return get_vertices_by_captions(g, captions)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_verse_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """
        Get verse by exact caption match.

        The verse caption has the format `{book} {chapter}:{verse number}`, e. g. Jn 1:11 or 2Pet 2:13.

        The book is a short abbreviation of a bible book. Here is a complete list of possible book abbreviations:

        - Acts (for Acts),
        - 2Pet (for II Peter),
        - Gal (for Galatians),
        - 1Kgs (for I Kings),
        - Ps (for Psalms),
        - 1Mac (for I Maccabees),
        - Esth (for Esther),
        - Hab (for Habakkuk),
        - Hag (for Haggai),
        - Jdt (for Judith),
        - Bar (for Baruch),
        - Zech (for Zechariah),
        - 1Cor (for I Corinthians),
        - Hos (for Hosea),
        - 1Mac (for III Maccabees),
        - Lk (for Luke),
        - 1Sam (for I Samuel),
        - Judg (for Judges),
        - Eccl (for Ecclesiastes),
        - Jonah (for Jonah),
        - Jn (for John),
        - Mt (for Matthew),
        - Prov (for Proverbs),
        - Lam (for Lamentations),
        - 2Kgs (for II Kings),
        - 1Chr (for I Chronicles),
        - Amos (for Amos),
        - 1Th (for I Thessalonians),
        - Phlm (for Philemon),
        - 2Tim (for II Timothy),
        - Zeph (for Zephaniah),
        - Nah (for Nahum),
        - Joel (for Joel),
        - Rom (for Romans),
        - Gen (for Genesis),
        - Jude (for Jude),
        - 2Cor (for II Corinthians),
        - Heb (for Hebrews),
        - 2Mac (for II Maccabees),
        - Wis (for Wisdom),
        - 2Jn (for II John),
        - Tob (for Tobit),
        - Sir (for Sirach),
        - Deut (for Deuteronomy),
        - Mal (for Malachi),
        - PrMan (for Prayer of Manasses),
        - 2Chr (for II Chronicles),
        - Ezr (for Ezra),
        - Dan (for Daniel),
        - 1Jn (for I John),
        - Ruth (for Ruth),
        - Col (for Colossians),
        - SS (for Song of Solomon),
        - Job (for Job),
        - EpJer (for Epistle of Jeremiah),
        - Mic (for Micah),
        - Jas (for James),
        - Phil (for Philippians),
        - Eph (for Ephesians),
        - 1Tim (for I Timothy),
        - Ex (for Exodus),
        - 3Jn (for III John),
        - Tit (for Titus),
        - Ez (for Ezekiel),
        - Num (for Numbers),
        - Mk (for Mark),
        - 2Th (for II Thessalonians),
        - Obad (for Obadiah),
        - 1Esd (for I Esdras),
        - 2Esd (for II Esdras),
        - 2Sam (for II Samuel),
        - 1Pet (for I Peter),
        - Josh (for Joshua),
        - Lev (for Leviticus),
        - Rev (for Revelation of John),
        - Jer (for Jeremiah),
        - Is (for Isaiah),
        - Neh (for Nehemiah).

        """
        try:
            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("verse").id_().toList()
            if not ids:
                raise ValueError(f"Verse not found: caption={caption}")

            return read_vertex_with_edges(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_verse_group_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """
        Get verse group existing in the database by exact caption match. The rules for verse caption are the same as for `get_verse_by_caption`,
        plus the following additional rules:

        If the verse group contains only one verse, its caption should be the same as the verse caption.

        If the verse group contains multiple successive verses from one chapter, its caption should be
        in the format `{book} {chapter}:{verse number}-{verse number}`,
        e. g. Jn 1:11-13 or 2Pet 2:13-15.

        If the verse group contains multiple successive verses from multiple chapters, its caption
        should be in the format `{book} {chapter}:{verse number}-{chapter}:{verse number}`,
        e. g. Jn 1:11-3:13 or 2Pet 1:1-2:15.

        If the verse group contains multiple verses, that are not successive, but are from the same chapter,
        its caption should be in the format `{book} {chapter}:{verse number},{verse number},{verse number}`,
        e. g. Jn 1:11,13,15 or 2Pet 2:13,15,18.

        If the verse group contains multiple verses, that are not successive, and are from different chapters,
        its caption should be in the format `{book} {chapter}:{verse number},{chapter}:{verse number},{chapter}:{verse number}`,
        e. g. Jn 1:11,2:13,3:15 or 2Pet 1:1,2:15,3:18.

        The group of unsuccessive verses can also contain subgroups of successive verses, in which case the caption should combine the rules described above,
        e. g. Jn 1:11-13,2:15,3:15-18 or 2Pet 1:1-2:15,3:18.

        If the verse group contains all verses from a chapter, its caption should be in the format `{book} {chapter}`, e. g. Jn 1 or 2Pet 2.^

        If the verse group contains all verses from multiple chapters, its caption should be in the format `{book} {chapter}-{chapter}`, e. g. Jn 1-3 or 2Pet 1-2.
        """
        try:
            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("verseGroup").id_().toList()
            if not ids:
                raise ValueError(f"Verse group not found: caption={caption}")

            return read_vertex_with_edges(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_verse_group(ctx: Context[ServerSession, AppContext], caption: str, relationships: dict[str, list[str]] | None = None, createdBy: str | None = None) -> dict[str, Any]:
        """
            Create a verse group vertex.

            The following relationships can be specified in the `relationships` parameter:
            - isSupportedBy
            - supports
            - isChallengedBy
            - challenges
            - refersTo
            - isReferredBy
            - contains
            - isContainedIn

            Each relationship should map to a list of captions of existing notions, verses, notionGroups, scholarlyWorks, verseGroups, or persons.

            `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
              claude:<model>; stored with `createdAt`, which the server sets.
        """
        try:
            edges_in = filter_backward_relationships(relationships or {})
            edges_in = reverse_backward_relationship_keys(edges_in)
            edges_out = filter_direct_relationships(relationships or {})
            g = get_g(ctx)
            return create_vertex_and_connect_by_captions(g, "verseGroup", {"caption": caption}, edges_out, edges_in, created_by=createdBy)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_verse_group_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """
        Delete verse group by caption.
        """
        try:
            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("verseGroup").id_().toList()
            if not ids:
                raise ValueError(f"Verse group not found: caption={caption}")
            return delete_vertex_by_id(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_notion_by_id(ctx: Context[ServerSession, AppContext], id: int) -> dict[str, Any]:
        """
        Get notion by id.
        """
        try:
            g = get_g(ctx)
            return read_vertex_with_edges(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_notion_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """
        Get notion by caption.
        """
        try:
            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("notion").id_().toList()
            if not ids:
                raise ValueError(f"Notion not found: caption={caption}")

            return read_vertex_with_edges(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_notion_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """
        Delete notion by caption.
        """
        try:
            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("notion").id_().toList()
            if not ids:
                raise ValueError(f"Notion not found: caption={caption}")
            return delete_vertex_by_id(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_notion_group_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """
        Delete notion group by caption.
        """
        try:
            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("notionGroup").id_().toList()
            if not ids:
                raise ValueError(f"Notion group not found: caption={caption}")
            return delete_vertex_by_id(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_notion_group_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """
        Read notion group by caption.
        """
        try:
            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("notionGroup").id_().toList()
            if not ids:
                raise ValueError(f"Notion group not found: caption={caption}")
            return read_vertex_with_edges(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_relationships(
        ctx: Context[ServerSession, AppContext],
        relationships: list[dict[str, str]],
        correction: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Create multiple relationships. Each relationship should be a dict with keys: relationship, sourceCaption, targetCaption,
        and optionally `reason` (why the edge is there; only on supports / challenges edges, on an
        interpretation's refersTo to a receptionPassageAnalysis and on a notionGroup's refersTo to a notion).

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        results = []
        try:
            g = get_g(ctx)
            journal = journal_for(correction)
            for rel in relationships:
                source = get_unique_vertex_by_caption(g, rel["sourceCaption"])
                target = get_unique_vertex_by_caption(g, rel["targetCaption"])
                result = create_edge(g, rel["relationship"], source["internal_id"], target["internal_id"], rel.get("reason"), journal)
                results.append(result)
            if journal is not None:
                journal.write(g)
            return results
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_relationship(
        ctx: Context[ServerSession, AppContext],
        relationship: str,
        sourceCaption: str,
        targetCaption: str,
        reason: str | None = None,
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Create a relationship of type `relationship` going from a vertex with `sourceCaption` to a vertex with `targetCaption.
        `reason` says why the edge is there; only on supports / challenges edges, on an
        interpretation's refersTo to a receptionPassageAnalysis and on a notionGroup's refersTo to a notion.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            source = get_unique_vertex_by_caption(g, sourceCaption)
            target = get_unique_vertex_by_caption(g, targetCaption)
            journal = journal_for(correction)
            out = create_edge(g, relationship, source["internal_id"], target["internal_id"], reason, journal)
            if journal is not None:
                out["corrections"] = journal.write(g)
            return out
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def set_relationship_reasons(
        ctx: Context[ServerSession, AppContext],
        relationships: list[dict[str, str]],
        correction: dict[str, str] | None = None) -> dict[str, Any]:
        """Store the `reason` on existing edges: why an interpretation supports or challenges a notion,
        or why an analysis supports, challenges or only reports an interpretation. Each item is a dict
        with keys relationship (`isSupportedBy` / `isChallengedBy` / `supports` / `challenges`, or
        `refersTo` from an interpretation to a receptionPassageAnalysis), sourceCaption,
        targetCaption (the two ends, as the relationship reads) and reason. Every edge is
        checked first (it must exist exactly once); nothing is changed when one fails.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            return set_reasons(get_g(ctx), relationships, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_relationship(
        ctx: Context[ServerSession, AppContext],
        relationship: str,
        sourceCaption: str,
        targetCaption: str,
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Delete all relationships of type `relationship` from `sourceCaption` to `targetCaption`.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            source = get_unique_vertex_by_caption(g, sourceCaption)
            target = get_unique_vertex_by_caption(g, targetCaption)
            edge_label = normalize_edge_label(relationship)

            count = (
                g.V(source["internal_id"])
                .outE(edge_label)
                .where(__.inV().hasId(target["internal_id"]))
                .count()
                .next()
            )

            (
                g.V(source["internal_id"])
                .outE(edge_label)
                .where(__.inV().hasId(target["internal_id"]))
                .drop()
                .iterate()
            )
            journal = journal_for(correction)
            if journal is not None and count:
                gremlin_helpers.journal_edge(journal, "-", edge_label, source, target)

            out = {
                "deleted_edges": int(count),
                "relationship": edge_label,
                "source": {
                    "label": source["label"],
                    "internal_id": source.get("internal_id"),
                    "caption": source.get("caption"),
                },
                "target": {
                    "label": target["label"],
                    "internal_id": target.get("internal_id"),
                    "caption": target.get("caption"),
                },
            }
            if journal is not None:
                out["corrections"] = journal.write(g)
            return out
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_relationships(
        ctx: Context[ServerSession, AppContext],
        relationships: list[dict[str, str]],
        correction: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Delete multiple relationships. Each should be a dict with keys: relationship,
        sourceCaption, targetCaption, as in `create_relationships`. All edges of that type
        between the two are deleted. Every caption is checked before anything is deleted.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.delete_relationships(g, relationships, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def move_relationships(
        ctx: Context[ServerSession, AppContext],
        sourceCaption: str,
        targetCaption: str,
        relationships: list[dict[str, str]],
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Move relationships from one vertex to another, keeping their properties: e.g. give
        some of a notion's interpretations to a notion split off it.

        Each item of `relationships` is `{relationship, otherCaption}`, the relationship
        named as `get_..._by_caption` shows it on the source vertex: `isSupportedBy`,
        `isChallengedBy`, `refersTo`, `contains` (outgoing), or `supports`, `isReferredBy`,
        `isContainedIn`, `isAnalyzedBy` (incoming). An edge the target already has is only
        removed from the source.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.move_relationships(g, sourceCaption, targetCaption, relationships, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_notion_groups_and_notions(
        ctx: Context[ServerSession, AppContext],
        searchText: str,
        limit: int = 100
    ) -> list[dict[str, Any]]:
        """Search for notion groups and notions by substring."""
        try:
            g = get_g(ctx)
            return search_vertices(g, ["notion", "notionGroup"], searchText, limit)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_quotation_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Get quotation by caption."""
        try:
            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("quotation").id_().toList()
            if not ids:
                raise ValueError(f"Quotation not found: caption={caption}")
            return read_vertex_with_edges(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_quotation(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        text: str,
        book: str,
        position: str,
        relationships: dict[str, list[str]] | None = None,
        createdBy: str | None = None,
    ) -> dict[str, Any]:
        """
            Create a quotation.

            The following relationships can be specified in the `relationships` parameter:
            - isContainedIn

            Each relationship should map to a list of captions of existing scholarlyWorks or persons.

            `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
              claude:<model>; stored with `createdAt`, which the server sets.
        """
        try:
            edges_in = filter_backward_relationships(relationships or {})
            edges_in = reverse_backward_relationship_keys(edges_in)
            edges_out = filter_direct_relationships(relationships or {})
            g = get_g(ctx)
            props = {
                "caption": caption,
                "text": text,
                "book": book,
                "position": position,
                "status": "new",
                "importIndex": -int(time.time()),
            }
            return create_vertex_and_connect_by_captions(g, "quotation", props, edges_out, edges_in, created_by=createdBy)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_quotations_by_status(
        ctx: Context[ServerSession, AppContext],
        status: str,
        limit: int
    ) -> list[dict[str, Any]]:
        """Get quotations by status (new, suspended, processed)."""
        try:
            validate_quotation_status(status)

            g = get_g(ctx)
            t = g.V().has('type', "quotation").has('status', status).order().by("importIndex", Order.desc)
            raw_list = t.limit(limit).valueMap(True).toList()
            return [flatten_value_map(r) for r in raw_list]
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def set_quotation_status(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        status: str
    ) -> dict[str, Any]:
        """
        Set quotation status by caption. Valid statuses: new, suspended, processed.
        """
        try:
            validate_quotation_status(status)

            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("quotation").id_().toList()
            if not ids:
                raise ValueError(f"Quotation not found: caption={caption}")

            g.V(ids[0]).property("status", status).iterate()
            return read_vertex_with_edges(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_quotation(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        text: str | None = None,
        book: str | None = None,
        position: str | None = None,
        status: str | None = None,
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Update an existing quotation, found by caption.

        Only the fields that are passed are changed; the ones left out keep their
        current values. At least one field must be given.
        Valid statuses: new, suspended, processed.
        Use `change_caption` to rename a quotation.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            if status is not None:
                validate_quotation_status(status)

            props = {
                "text": text,
                "book": book,
                "position": position,
                "status": status,
            }
            props = {k: v for k, v in props.items() if v is not None}

            g = get_g(ctx)
            return update_vertex_properties_by_caption(g, "quotation", caption, props, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_quotation_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """
        Delete quotation by caption.
        """
        try:
            g = get_g(ctx)
            ids = g.V().has("caption", caption).hasLabel("quotation").id_().toList()
            if not ids:
                raise ValueError(f"Quotation not found: caption={caption}")
            return delete_vertex_by_id(g, ids[0])
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_scholarly_work_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Get a scholarly work (a modern academic study of the Bible) by caption."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, "scholarlyWork")
            return read_vertex_with_edges(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_scholarly_work(ctx: Context[ServerSession, AppContext], caption: str, createdBy: str | None = None) -> dict[str, Any]:
        """Create a scholarlyWork vertex (a modern academic study of the Bible).

        `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
          claude:<model>; stored with `createdAt`, which the server sets.
        """
        try:
            g = get_g(ctx)
            return create_vertex_and_connect_by_captions(g, "scholarlyWork", {"caption": caption}, {}, {}, created_by=createdBy)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_scholarly_work_by_caption(ctx: Context[ServerSession, AppContext], caption: str) -> dict[str, Any]:
        """Delete a scholarly work by caption."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, "scholarlyWork")
            return delete_vertex_by_id(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_person(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        properties: dict[str, Any] | None = None,
        relationships: dict[str, list[str]] | None = None,
        createdBy: str | None = None,
    ) -> dict[str, Any]:
        """
            Create a person vertex: an author or another historical or modern person.

            Optional `properties`:
            - shortName — compact form that prefixes the captions of the author's
              receptionPassages, e.g. "Cyril of Alexandria", "Ps.-Athanasius",
              "Chrysostom (?)"
            - nameLatin, abbreviation — Latin name, sigla (e.g. CYR-ALE)
            - source, sourceId, sourceKey, sourceUrl — provenance, e.g. "biblindex" /
              "28" / "biblindex:28" / the API iri

            The following relationships can be specified in the `relationships` parameter:
            - contains — captions of existing quotations
            - isContainedIn
            - refersTo / isReferredBy

            To link a receptionWork to its author use `create_relationship` with
            `writtenBy`, the work as source and the person as target: that edge label
            is not accepted here.

            `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
              claude:<model>; stored with `createdAt`, which the server sets.
        """
        try:
            edges_in = filter_backward_relationships(relationships or {})
            edges_in = reverse_backward_relationship_keys(edges_in)
            edges_out = filter_direct_relationships(relationships or {})
            g = get_g(ctx)
            props = {**(properties or {}), "caption": caption}
            return create_vertex_and_connect_by_captions(g, "person", props, edges_out, edges_in, created_by=createdBy)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_person_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """
        Get a person by caption, with all its relationships.

        The works of an author are listed under `writtenBy`, although the edge
        goes from the work to the person.
        """
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, "person")
            return read_vertex_with_edges(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_person(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        properties: dict[str, Any],
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Update a person, found by caption.

        Only the properties that are passed are changed; the ones left out keep their
        current values. See `create_person` for the list of properties.
        Use `change_caption` to rename a person.

        Changing `shortName` does not rewrite the captions of the author's existing
        receptionPassages: `scripts/import_biblindex.py --update-captions --apply`
        does that for the imported ones.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            return update_vertex_properties_by_caption(g, "person", caption, properties, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_person_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Delete a person by caption, with all its edges."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, "person")
            return delete_vertex_by_id(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_persons(
        ctx: Context[ServerSession, AppContext],
        searchText: str,
        limit: int = 100
    ) -> list[dict[str, Any]]:
        """Search for persons by caption substring (case-sensitive)."""
        try:
            g = get_g(ctx)
            return search_vertices(g, ["person"], searchText, limit)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_reception_work(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        properties: dict[str, Any] | None = None,
        relationships: dict[str, list[str]] | None = None,
        createdBy: str | None = None,
    ) -> dict[str, Any]:
        """
            Create a receptionWork vertex: a pre-critical work that receives Scripture
            (patristic, rabbinic, medieval — an author read as a witness of reception,
            not as modern scholarship, which is `scholarlyWork`).

            Optional `properties`:
            - title, titleLatin, abbreviation — name as given, Latin name, sigla (e.g. IO.COM)
            - language — grc, la, syc, cop (several separated by "; ")
            - corpusPath — path of the work's file from the root of the normalized corpus,
              e.g. "tlg2042_ORIGENES/tlg2042.005_.../tlg2042.005_....xml". A filled
              corpusPath means the link to the text is established. When the corpus
              splits the work over several files, list all paths separated by "; ",
              in the order of the work.
            - ctsUrn — work-level CTS URN, e.g. "urn:cts:greekLit:tlg2042.tlg005".
              Read it from the `<idno type="CTS-URN">` of that file, do not guess it.
              For several files: their URNs, "; "-separated, in the corpusPath order.
            - corpusLocator — how the passages' coordinates (edition, locus, page, line,
              as biblIndex gives them) are read in the corpusPath file: a JSON object,
              passed as an object or a JSON string, stored as compact JSON. Its format
              is theo-research's docs/corpus-locator.md, e.g.
              {"page": {"marked": "div", "volume": "2", "line": "n"}}.
              The server checks only that it is a JSON object.
            - tlgAuthorId — TLG author number, padded, e.g. "tlg2042" (temporary field:
              raw material for matching the work to the corpus)
            - clavis — external identifier, e.g. "CPG5208"
            - dateNotBefore, dateNotAfter — years, as integers
            - fragmentary — true if the work survives only in fragments
            - source, sourceId, sourceUrl — provenance, e.g. "biblindex" / "8298" / the API iri
            - note

            The following relationships can be specified in the `relationships` parameter:
            - contains — captions of existing receptionPassages
            - isContainedIn
            - refersTo / isReferredBy

            To link the work to its author (`writtenBy` to a person) use
            `create_relationship`: that edge label is not accepted here.

            `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
              claude:<model>; stored with `createdAt`, which the server sets.
        """
        try:
            edges_in = filter_backward_relationships(relationships or {})
            edges_in = reverse_backward_relationship_keys(edges_in)
            edges_out = filter_direct_relationships(relationships or {})
            g = get_g(ctx)
            props = {**(properties or {}), "caption": caption}
            return create_vertex_and_connect_by_captions(g, "receptionWork", props, edges_out, edges_in, created_by=createdBy)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_reception_work_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Get a reception work by caption, with all its relationships."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, "receptionWork")
            return read_vertex_with_edges(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_reception_work(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        properties: dict[str, Any],
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Update a reception work, found by caption.

        Only the properties that are passed are changed; the ones left out keep their
        current values. See `create_reception_work` for the list of properties.
        Use `change_caption` to rename a reception work.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            return update_vertex_properties_by_caption(g, "receptionWork", caption, properties, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_reception_work_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Delete a reception work by caption, with all its edges."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, "receptionWork")
            return delete_vertex_by_id(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_reception_passage(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        properties: dict[str, Any] | None = None,
        relationships: dict[str, list[str]] | None = None,
        createdBy: str | None = None,
    ) -> dict[str, Any]:
        """
            Create a receptionPassage vertex: a passage of a receptionWork that quotes
            Scripture or alludes to it.

            Optional `properties` — the locus as the source prints it:
            - edition, editionName — sigla and name of the edition, e.g. "SC130"
            - locusStart, locusEnd — logical path within the work, dotted: "1.4", "OS.1.12"
            - locusLevels — which biblIndex levels that path holds, dotted, in the order
              book, chapter, paragraph: "chapter.paragraph" for "16.38". Without it
              "16.38" could also be book.paragraph. Applies to locusStart and locusEnd.
            - pageStart, pageEnd, lineStart, lineEnd — integers
            - subpageStart, subpageEnd — column within the page, e.g. "A" for PL col. 312A
            - citation — the source's own composite label, kept verbatim

            Pointer into the normalized corpus:
            - ctsUrn — full URN with the passage, e.g.
              "urn:cts:greekLit:tlg2042.tlg005:1.4.25-1.4.26"
            - ctsUrnStatus — exact, approximate (resolved to a chapter or section only),
              or unresolved

            The biblical reference as the source states it:
            - reference — e.g. "Jn 8:21"
            - referenceSystem — versification the reference is keyed to: Vg, NTG, JB, RST
            - referenceType — quotation, allusion, lemma, paraphrase
            - certainty — certain, uncertain
            - verificationStatus — checked, unchecked, error
            - sourceTags — the source's own vocabulary verbatim, separated by "; "

            Text:
            - textOriginal, textLanguage, textNormalized (accent-folded, for corpus search)
            - textEn, textRu, textDe — translations

            Provenance and notes:
            - attributedTo — the earlier author this passage is reported to quote
            - source, sourceId, sourceKey — e.g. "biblindex" / "1608701" / "biblindex:1608701".
              sourceKey is the identity used for re-import and deduplication.
            - note

            The following relationships can be specified in the `relationships` parameter:
            - refersTo — captions of existing verses or verseGroups
            - isContainedIn — caption of the containing receptionWork
            - isReferredBy, contains

            For `isParallelTo` (a passage parallel to another passage) use
            `create_relationship`: that edge label is not accepted here.

            `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
              claude:<model>; stored with `createdAt`, which the server sets.
        """
        try:
            edges_in = filter_backward_relationships(relationships or {})
            edges_in = reverse_backward_relationship_keys(edges_in)
            edges_out = filter_direct_relationships(relationships or {})
            g = get_g(ctx)
            props = {**(properties or {}), "caption": caption}
            return create_vertex_and_connect_by_captions(g, "receptionPassage", props, edges_out, edges_in, created_by=createdBy)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_reception_passage_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """
        Get a reception passage by caption, with all its relationships.

        The response also carries a `receptionWork` summary — caption, tlgAuthorId,
        corpusPath, ctsUrn and corpusLocator of the containing work — which is what
        locates the passage in the normalized corpus. It is null when the passage is not
        contained in any reception work.
        """
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, "receptionPassage")
            return read_reception_passage_with_work(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_reception_passage(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        properties: dict[str, Any],
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Update a reception passage, found by caption.

        Only the properties that are passed are changed; the ones left out keep their
        current values. See `create_reception_passage` for the list of properties.
        Use `change_caption` to rename a reception passage.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            return update_vertex_properties_by_caption(g, "receptionPassage", caption, properties, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_reception_passage_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Delete a reception passage by caption, with all its edges."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, "receptionPassage")
            return delete_vertex_by_id(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_reception_works_and_passages(
        ctx: Context[ServerSession, AppContext],
        searchText: str,
        limit: int = 100
    ) -> list[dict[str, Any]]:
        """Search for reception works and reception passages by caption substring."""
        try:
            g = get_g(ctx)
            return search_vertices(g, ["receptionWork", "receptionPassage"], searchText, limit)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_reception_passages(
        ctx: Context[ServerSession, AppContext],
        receptionWorkCaption: str | None = None,
        startVerseCaption: str | None = None,
        endVerseCaption: str | None = None,
        includeVerseGroups: bool = True,
        excludeVerseCaptions: list[str] | None = None,
        hasCorpusPath: bool | None = None,
        offset: int = 0,
        limit: int = 50,
        notAnalyzedBy: str | None = None,
        notAnalyzedUnderVersion: str | None = None,
        notFailedOnBy: str | None = None,
        notFailedOnUnderVersion: str | None = None,
        workDateNotBeforeMax: int | None = None,
        workDateNotAfterMax: int | None = None,
    ) -> dict[str, Any]:
        """
            List reception passages: `offset` items skipped, at most `limit` returned.

            All criteria are optional and combine with AND; with none, you get a page
            of all the passages of the graph.

            `receptionWorkCaption` keeps the passages of that reception work (the exact
            caption; `list_reception_works_and_passages` finds it by substring).

            `startVerseCaption` / `endVerseCaption` keep the passages that refer to any
            verse of a range of Scripture. The captions are in the `{book} {chapter}:{verse}`
            form used everywhere else (see `get_verses_by_captions` for the list of book
            abbreviations), e. g. `startVerseCaption="Jn 1:1"`, `endVerseCaption="Jn 1:18"`.
            The range may cross chapters and books — the bounds are read as positions in
            the canonical order of the Bible — but covers at most 1000 verses.
            `endVerseCaption` omitted means the single verse `startVerseCaption`; it
            cannot be given without `startVerseCaption`.

            A passage is counted when it refers to a verse of the range directly
            (`receptionPassage -refersTo-> verse`) or through a verse group that
            contains such a verse (`receptionPassage -refersTo-> verseGroup
            -contains-> verse`) — that is how chapter-, multi-verse- and whole-book
            references are recorded. Pass `includeVerseGroups=false` to keep only the
            passages that name a verse of the range itself.

            `excludeVerseCaptions` leaves out every passage that refers to one of these
            verses or verse groups, even if it also matches the criteria above. Typical
            use is to drop too broad references: `["Jn", "Jn 2"]` removes the passages
            referring to the Gospel of John as a whole or to its chapter 2 as a whole.
            The match is exact, on what the passage refers to (see `refersTo` in the
            result): excluding "Jn 2" keeps the passages that refer to "Jn 2:1" or
            "Jn 2:1-11", and excluding "Jn" does not remove the rest of John. A caption
            that no verse or verse group bears is an error. `total` and paging count
            the passages left after the exclusion. This is not a criterion: alone, it
            leaves `total` null and the order unsorted.

            `hasCorpusPath` filters by whether we have the text of the passage, that is
            whether its reception work is linked to a file of the normalized corpus
            (`corpusPath`):
            - true  — only passages of works with a filled `corpusPath`
            - false — only passages of works without it (missing or empty)
            - omitted — no filtering
            It does not say that the passage's locus has been resolved inside the
            file (see `ctsUrnStatus` for that). Like `excludeVerseCaptions`, it is not
            a criterion: alone, it leaves `total` null and the order unsorted.

            `notAnalyzedBy` / `notAnalyzedUnderVersion` find the passages still to be
            analysed (see `create_reception_passage_analysis`):
            - both — leaves out the passages that have an analysis by that analyst
              under that classification version; analyses by others, or under other
              versions, do not count
            - `notAnalyzedBy` alone — passages the analyst has not analysed under
              any version
            - `notAnalyzedUnderVersion` alone — passages nobody has analysed under
              that version
            `notAnalyzedBy` is a substring of the stored `analyst`, as in
            `list_reception_passage_analyses`: "model=claude-opus-5-5" counts the
            model's analyses whatever the skill version or effort, a full analyst
            string is narrower. A misspelled analyst matches no analysis and so
            leaves nothing out. `notAnalyzedUnderVersion` is exact, e.g. "0.4".
            These are not criteria either: without a work or a verse range `total`
            is null and the order unsorted.

            `notFailedOnBy` / `notFailedOnUnderVersion` leave out, in the same way,
            the passages an analysis run failed on (`failedOn`, see
            `update_reception_passage_analysis_run`): they match the `analyst` and
            `classificationVersion` of that run.

            `workDateNotAfterMax` / `workDateNotBeforeMax` limit the period by the
            dates of the passage's work:
            - `workDateNotAfterMax=500` — only works whose `dateNotAfter` is at most
              500, that is works certainly written by the end of the 5th century
            - `workDateNotBeforeMax=500` — only works whose `dateNotBefore` is at
              most 500, that is works that may have been written by then (a wider
              net: a work dated 401–899 passes)
            A work lacking the date in question passes, since an undated work may
            still belong to the period. Given both, both hold. Like `hasCorpusPath`,
            they are not criteria: alone, they leave `total` null and the order
            unsorted.

            A passage leaves this list once its analysis is stored. So when analysing
            in batches, ask again with the same `offset` instead of advancing it, or
            passages will be skipped.

            With a criterion, the passages are ordered by caption and `total` is the
            number of all matches, which tells you how far to page. Without any,
            `total` is null and the order is the database's own, not alphabetical (the
            graph holds too many passages to sort or count them); a page shorter than
            `limit` is the last one.

            Each passage carries its own properties, a `receptionWork` summary (caption,
            corpusPath, ctsUrn, corpusLocator) of the work it belongs to, and `refersTo`
            — the verses and verse groups it actually points at.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.list_reception_passages(
                g, startVerseCaption, endVerseCaption, receptionWorkCaption,
                includeVerseGroups, offset, limit, excludeVerseCaptions,
                hasCorpusPath, notAnalyzedBy, notAnalyzedUnderVersion,
                notFailedOnBy, notFailedOnUnderVersion, workDateNotBeforeMax,
                workDateNotAfterMax,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_reception_works(
        ctx: Context[ServerSession, AppContext],
        hasCorpusPath: bool | None = None,
        offset: int = 0,
        limit: int = 100,
        dateNotBeforeMax: int | None = None,
        dateNotAfterMax: int | None = None,
    ) -> list[dict[str, Any]]:
        """
            List reception works, ordered by caption: `offset` items skipped,
            at most `limit` returned.

            `hasCorpusPath` filters by whether the work is already linked to a file
            of the normalized corpus:
            - true  — only works with a filled `corpusPath`
            - false — only works still unmatched (property missing or empty)
            - omitted — all reception works

            `dateNotAfterMax` keeps the works whose `dateNotAfter` is at most this
            year (e.g. 500: certainly written by then); `dateNotBeforeMax` those whose
            `dateNotBefore` is (e.g. 500: possibly written by then). A work lacking
            the date in question is kept, since an undated work may still belong to
            the period. Given both, both hold.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.list_reception_works(
                g, hasCorpusPath, offset, limit, dateNotBeforeMax, dateNotAfterMax
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    _marker_lines = "\n".join(
        f"              {marker} — {meaning}" for marker, meaning in rc.FAILURE_MARKERS.items()
    )

    @mcp.tool(description=f"""
            Record the result of classifying one receptionPassage against the
            classification of reception passages (theo-research,
            `classifications/reception-passages.md`). Creates a
            receptionPassageAnalysis vertex linked `analyzes` -> the passage. A passage
            may have any number of analyses; a re-analysis (another analyst, another
            classification version) is a new analysis, not an update.

            Required:
            - passageCaption — exact caption of the receptionPassage
            - analyst — who made the analysis, in one of two forms:
              `human:<name>`, e.g. "human:Jane Doe"
              `ai:<agent>; model=<model id>[; skill=<skill name>@<skill version>][; effort=<level>][; skillDate=<YYYY-MM-DD>]`, e.g.
              "ai:claude-code; model=claude-opus-5-5; skill=refine-reception-classification@795ca95".
              The model id is the exact one, with its version. The skill version is the
              short git commit of the skill's folder in its repository
              (`git log -1 --format=%h -- <skill folder>`), with "+dirty" appended
              when the skill has uncommitted changes.
            - classificationVersion — the version the passage was classified under, e.g. "0.4"

            Optional:
            - runCaption — the receptionPassageAnalysisRun this analysis is made in;
              the run gets a `contains` edge to it
            - classification — {{dimension id: value or list of values}}, with the dimension
              and value ids exactly as the classification file of that version has them,
              e.g. {{"R.wording": "recast", "R.function": ["naming", "proof"]}}. In a list
              the first value is the main one. "n/a" marks a dimension whose
              `Applies when` condition failed.
              When the analyst could not apply a dimension, it takes a failure marker
              instead of a value:
{_marker_lines}
              Markers may follow values, at most one of each kind, e.g.
              ["exegesis", "!undecided[polemic|doctrinal]"].
              Explain each failure in `analystNotes`.
            - properties — the text the analysis was made on:
              - textBefore — the text preceding the passage, for context
              - textPassage — the text of the passage with its reference to Scripture
              - textAfter — the text following the passage, for context
              - translationEn — one English translation of textBefore, textPassage and
                textAfter together, with the passage itself marked off by exactly one
                pair of signs: "…before ▶ the passage ◀ after…"
              - translationRu — the same in Russian, with the same single ▶ … ◀ pair
              what the analysis cost (leave out what was not measured, do not estimate):
              - tokens spent on the analysis, by kind, each a whole number, as the
                `usage` of the Anthropic API reports them (each kind is priced
                differently):
                - tokensInput — input read without the cache (`input_tokens`)
                - tokensCacheWrite5m — input written to the cache for 5 minutes
                  (`cache_creation.ephemeral_5m_input_tokens`)
                - tokensCacheWrite1h — input written to the cache for 1 hour
                  (`cache_creation.ephemeral_1h_input_tokens`)
                - tokensCacheRead — input read from the cache (`cache_read_input_tokens`)
                - tokensOutput — output, thinking included (`output_tokens`)
              - durationSeconds — time the analysis took, in seconds, may have a
                fraction, e.g. 1.1
              - costUsd — the price of those tokens in US dollars, as the agent's
                client works it out from its own price list (Claude Code:
                `total_cost_usd`), e.g. 1.4361; the token counts stay the primary
                record, since prices change
              short descriptions of the reading the classification rests on:
              - referencePurpose — what the author refers to Scripture for here
              - contextPurpose — what the surrounding argument unit is doing
              - contextQuestion — the implied question the unit answers
              - contextAnswer — the unit's answer to that question
              - contextRejectedAnswer — the implied alternative answer the unit refutes
            and the exegesis of the reference:
              - referenceExegesis — the meanings the passage draws from Scripture that
                are not evident from the text itself, one per line; "—" if none
              and the rest of the analysis:
              - strainedDimensions — dimension ids whose value fits only with strain (~)
              - opponents — the individual opponents, "; "-separated, each as
                "<family or kind>: <name>", e.g. "anomoeans: Eunomius; arians: Arius"
              - evidence — what each value rests on: lines and words, one line per
                dimension, e.g. "R.wording: 305.30 «φάγωμεν αὐτοῦ τῆς σαρκός»"
              - analystNotes — the analyst's own remarks: why a dimension failed, which
                dimensions or values should be reworked, doubts about the text
              a person's verdict, normally set later with `update_reception_passage_analysis`:
              - reviewStatus — "unreviewed" (the default), "accepted" or "rejected".
                A verdict (accepted, rejected) needs `reviewer`; a rejected analysis is not
                redone by the same procedure: whether and how it is handled is decided
                apart from this field. Null sets it back to unreviewed.
              - reviewer — the person who reviewed it, e.g. "Konstantin Malyshev"
              - reviewedAt — when, ISO 8601 with a time zone as `createdAt`; default: now,
                whenever the verdict is new
              - reviewNote — the reviewer's comment: why the analysis was accepted or
                rejected, what is wrong with it, or what was checked. These three may be
                set at any status; none is dropped by a change of status.

            The server does not know the classification and trusts the analyst to have
            applied the version named in `classificationVersion`: it checks only the form
            of what it gets — dimension ids R.<kebab-case> / C.<kebab-case>, value ids in
            kebab-case, the markers above. Whether a value exists in that version, and
            whether a dimension takes one value or several, is not checked.
            Every dimension reads back as a list. The result lists the dimensions with
            a failure marker in `failedDimensions`.
            The caption is made from the passage caption and `createdAt`:
            "<passage caption> @ <createdAt>".

            `createdBy` — who creates it: user:<login>, script:<script>@<run caption> or
              claude:<model>; stored with `createdAt`, which the server sets.
        """)
    def create_reception_passage_analysis(
        ctx: Context[ServerSession, AppContext],
        passageCaption: str,
        analyst: str,
        classificationVersion: str,
        classification: dict[str, str | list[str]] | None = None,
        properties: dict[str, Any] | None = None,
        runCaption: str | None = None,
        createdBy: str | None = None,
    ) -> dict[str, Any]:
        try:
            g = get_g(ctx)
            return create_analysis(
                g, passageCaption, analyst, classificationVersion,
                classification, properties, runCaption, createdBy,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_reception_passage_analysis_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """
        Get a reception passage analysis by caption ("<passage caption> @ <createdAt>").

        `classification` holds the dimensions keyed by dimension id; `receptionPassage`
        is {internal_id, caption} of the analysed passage. To find the analyses of a
        passage, use `list_reception_passage_analyses` with `passageCaption`.
        """
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, ANALYSIS_LABEL)
            return read_reception_passage_analysis(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_reception_passage_analysis(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        classification: dict[str, str | list[str] | None] | None = None,
        analyst: str | None = None,
        classificationVersion: str | None = None,
        properties: dict[str, Any] | None = None,
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Correct a reception passage analysis, found by caption.

        Only what is passed changes. In `classification` and `properties`, a null or
        empty value clears that dimension or field. The formats are those of
        `create_reception_passage_analysis`. `failedDimensions` follows the
        dimensions.

        A classification under another version, or by another analyst, is a new
        analysis: create it instead of overwriting this one.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            return update_analysis(
                g, caption, classification, analyst, classificationVersion, properties,
                journal_for(correction),
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_reception_passage_analysis_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Delete a reception passage analysis by caption. The passage itself stays."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, ANALYSIS_LABEL)
            return delete_vertex_by_id(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_reception_passage_analyses(
        ctx: Context[ServerSession, AppContext],
        passageCaption: str | None = None,
        analyst: str | None = None,
        classificationVersion: str | None = None,
        withFailures: bool | None = None,
        offset: int = 0,
        limit: int = 50,
        runCaption: str | None = None,
        reviewStatus: str | None = None,
        startVerseCaption: str | None = None,
        endVerseCaption: str | None = None,
        includeVerseGroups: bool = True,
        excludeVerseCaptions: list[str] | None = None,
        latestOnly: bool = False,
        withInterpretationBuildRun: bool | None = None,
    ) -> dict[str, Any]:
        """
        List reception passage analyses, newest first: `offset` skipped, at most
        `limit` returned; `total` counts all matches.

        Filters, all optional:
        - passageCaption — only the analyses of that receptionPassage
        - startVerseCaption / endVerseCaption — only the analyses of passages that
          refer to a verse of that range, read as in `list_reception_passages`:
          `{book} {chapter}:{verse}` captions, canonical order, at most 1000 verses,
          `endVerseCaption` omitted for a single verse; a passage counts through a
          verse group that contains such a verse unless `includeVerseGroups=false`.
          The result then carries `range`.
        - excludeVerseCaptions — leave out the analyses of passages that refer to
          one of these verses or verse groups (exact captions), e.g. `["Jn"]` for
          references to the whole Gospel
        - latestOnly — of the matching analyses of each passage, only the newest
        - withInterpretationBuildRun — true: only analyses some interpretationBuildRun analyzes;
          false: only those no interpretationBuildRun has gone through yet (with
          latestOnly, applied to the newest analysis of each passage)
        - runCaption — only the analyses of that receptionPassageAnalysisRun
        - analyst — substring of the analyst, e.g. "human:" or "model=claude-opus-5-5"
        - classificationVersion — exact version, e.g. "0.4"
        - withFailures — true: only analyses where some dimension carries a failure
          marker (`!no-fit`, `!undecided[...]`, `!ill-posed`, `!insufficient-text`);
          false: only analyses without one. Read `failedDimensions` and
          `analystNotes` to see what failed and why.
        - reviewStatus — "unreviewed", "accepted" or "rejected" (see `reviewStatus` of
          `create_reception_passage_analysis`)
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.list_reception_passage_analyses(
                g, passageCaption, analyst, classificationVersion, offset, limit, withFailures,
                runCaption, reviewStatus, startVerseCaption, endVerseCaption,
                includeVerseGroups, excludeVerseCaptions, latestOnly, withInterpretationBuildRun,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_reception_passage_analysis_run(
        ctx: Context[ServerSession, AppContext],
        caption: str | None = None,
        startedAt: str | None = None,
        properties: dict[str, Any] | None = None,
        analysisCaptions: list[str] | None = None,
        failedPassages: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """
        Create a receptionPassageAnalysisRun: one batch run of passage analyses,
        linked `contains` -> each of its receptionPassageAnalysis vertices.

        - caption — default "Analysis run <startedAt>"
        - startedAt — ISO 8601 with a time zone; default: now
        - analysisCaptions — existing analyses to take in; an analysis belongs to
          one run only. A new analysis can join with `runCaption` of
          `create_reception_passage_analysis`.
        - failedPassages — passages the run tried and got no storable analysis
          of, linked run -`failedOn`-> receptionPassage. Each is
          {passageCaption, failureKind, failureReason}; failureKind is
          no-analysis (the agent wrote none), rejected (what it wrote failed the
          checks) or repeated-error (given up after several failed sessions)
        - properties, all optional:
          - runStatus — running, completed or interrupted
          - finishedAt — ISO 8601 with a time zone
          - analyst, classificationVersion — as in the analyses
          - selectionCriteria — how the passages were chosen, free text
          - passagesSelected, passagesStored, passagesSkipped, passagesFailed
          - durationSeconds — wall clock of the whole run
          - costUsd, tokensInput, tokensCacheWrite5m, tokensCacheWrite1h,
            tokensCacheRead, tokensOutput — of the whole run, failed sessions
            included
          - comments — remarks made in the course of the run
          - problems — what went wrong
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.create_reception_passage_analysis_run(
                g, caption, startedAt, properties, analysisCaptions, failedPassages
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_reception_passage_analysis_run_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """
        Get an analysis run by caption. `analyses` lists the caption and passage of
        each of its analyses; their full content is returned by
        `list_reception_passage_analyses` with `runCaption`. `failedOn` lists the
        passages the run failed on, with failureKind and failureReason.
        """
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, gremlin_helpers.RUN_LABEL)
            return gremlin_helpers.read_reception_passage_analysis_run(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_reception_passage_analysis_run(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        properties: dict[str, Any] | None = None,
        newCaption: str | None = None,
        startedAt: str | None = None,
        addAnalysisCaptions: list[str] | None = None,
        addFailedPassages: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """
        Change an analysis run, found by caption. Only what is passed changes; a
        null or empty value in `properties` clears it. The properties are those of
        `create_reception_passage_analysis_run`; a text such as `comments` is
        replaced, not appended to. `addAnalysisCaptions` takes more analyses in.
        `addFailedPassages` adds failed passages (items as `failedPassages`
        of `create_reception_passage_analysis_run`); a passage the run has already
        failed on gets the new kind and reason. To take one back, use
        `delete_relationship` with `failedOn`, the run and the passage.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.update_reception_passage_analysis_run(
                g, caption, properties, newCaption, startedAt, addAnalysisCaptions,
                addFailedPassages,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_reception_passage_analysis_runs(
        ctx: Context[ServerSession, AppContext],
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """
        List analysis runs, newest first, each with `analysisCount` and
        `failedOnCount`: `offset`
        skipped, at most `limit` returned; `total` counts all runs.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.list_reception_passage_analysis_runs(g, offset, limit)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_reception_passage_analysis_run_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Delete an analysis run by caption. Its analyses stay."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, gremlin_helpers.RUN_LABEL)
            return delete_vertex_by_id(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_interpretation_build_run(
        ctx: Context[ServerSession, AppContext],
        caption: str | None = None,
        startedAt: str | None = None,
        properties: dict[str, Any] | None = None,
        interpretationCaptions: list[str] | None = None,
        analysisCaptions: list[str] | None = None,
    ) -> dict[str, Any]:
        """
        Create an interpretationBuildRun: one batch run that puts the meanings of analyses
        (their `referenceExegesis`) into interpretations, as theo-research's build_interpretations.py does.

        - caption — default "Interpretation build run <startedAt>"; must be new
        - startedAt — ISO 8601 with a time zone; default: now
        - interpretationCaptions — interpretations the run made or gave more meanings:
          run -`refersTo`-> interpretation (how many of each: `interpretationsCreated`,
          `interpretationsExtended`)
        - analysisCaptions — receptionPassageAnalyses whose meanings the run placed:
          run -`analyzes`-> analysis
        - properties, all optional:
          - runStatus — running, completed or interrupted
          - finishedAt — ISO 8601 with a time zone
          - analyst — as in the analyses
          - selectionCriteria — which meanings were taken (a verse, a range), free text
          - meaningsSelected — the meanings the criteria gave that were not placed yet
          - meaningsPlaced, meaningsWithdrawn (taken out of their interpretations because
            their passage was analyzed again), callsMade (model calls)
          - interpretationsCreated, interpretationsExtended — of the interpretations it refers to
          - personsCreated — persons the run added as the holders of reported readings
          - durationSeconds — wall clock of the whole run
          - costUsd, tokensInput, tokensCacheWrite5m, tokensCacheWrite1h,
            tokensCacheRead, tokensOutput — of the whole run
          - comments — remarks made in the course of the run
          - problems — what went wrong
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.create_interpretation_build_run(
                g, caption, startedAt, properties,
                {"refersTo": interpretationCaptions, "analyzes": analysisCaptions},
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_interpretation_build_run_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """
        Get an interpretation build run by caption, with the captions of its `interpretations`
        (`refersTo`) and `analyses` (`analyzes`) and their counts. Read from an interpretation,
        the run is among `isReferredBy`; from an analysis, `isAnalyzedBy`.
        """
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, gremlin_helpers.INTERPRETATION_RUN_LABEL)
            return gremlin_helpers.read_interpretation_build_run(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_interpretation_build_run(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        properties: dict[str, Any] | None = None,
        newCaption: str | None = None,
        startedAt: str | None = None,
        addInterpretationCaptions: list[str] | None = None,
        addAnalysisCaptions: list[str] | None = None,
    ) -> dict[str, Any]:
        """
        Change an interpretation build run, found by caption. Only what is passed changes; a
        null or empty value in `properties` clears it. The properties are those of
        `create_interpretation_build_run`; a text such as `comments` is replaced, not
        appended to. `addInterpretationCaptions` / `addAnalysisCaptions` add edges (one
        already there is kept); to take one back, use `delete_relationship` with
        `refersTo` or `analyzes`.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.update_interpretation_build_run(
                g, caption, properties, newCaption, startedAt,
                {"refersTo": addInterpretationCaptions, "analyzes": addAnalysisCaptions},
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_interpretation_build_runs(
        ctx: Context[ServerSession, AppContext],
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """
        List interpretation build runs, newest first, each with `interpretationCount` and
        `analysisCount`: `offset` skipped, at most `limit` returned; `total` counts
        all runs.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.list_interpretation_build_runs(g, offset, limit)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_interpretation_build_run_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Delete an interpretation build run by caption. Its interpretations and analyses stay."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, gremlin_helpers.INTERPRETATION_RUN_LABEL)
            return delete_vertex_by_id(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_notion_build_run(
        ctx: Context[ServerSession, AppContext],
        caption: str | None = None,
        startedAt: str | None = None,
        properties: dict[str, Any] | None = None,
        notions: list[dict[str, str]] | None = None,
        notionGroups: list[dict[str, str]] | None = None,
        interpretationCaptions: list[str | dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """
        Create a notionBuildRun: one batch run that builds notions out of interpretations,
        as theo-research's build_notions.py does.

        - caption — default "Notion build run <startedAt>"; must be new
        - startedAt — ISO 8601 with a time zone; default: now
        - notions — what the run did to notions, a list of {caption, role}, role one of:
          created, linked (given more interpretations), rewritten, mergedInto (others were
          merged into it), split (made from a notion the run split), moved (to another
          group), referenced (a group's refersTo to it added or withdrawn):
          run -`refersTo`{role}-> notion. One notion may have several roles. A
          notion counts as machine-made (`list_notions` createdByRun) through its
          `created` edge, so every notion a run makes needs one
        - notionGroups — {caption, role}, role: created or rewritten
        - interpretationCaptions — the interpretations the run took, those that rest on no
          notion too: run -`analyzes`-> interpretation. Each is a caption, or {caption, hash}:
          the hash of what the run read of it (its caption and description), kept as `hash` on
          the `analyzes` edge, so that a later run can tell whether the interpretation changed
          since (`list_interpretations` includeNotionAnalyses). Passing a hash for an edge that
          exists sets it
        - properties, all optional:
          - runStatus — running, completed or interrupted
          - mode — initial, incremental or revision
          - finishedAt, analyst, selectionCriteria
          - interpretationsSelected, interpretationsLinked, interpretationsWithoutNotion
          - notionsCreated, notionsLinked, notionsMerged, notionsSplit, notionsRewritten,
            notionsDeleted, groupsCreated, groupsDeleted, callsMade
          - referencesAdded, referencesRemoved — `notionGroup -refersTo-> notion` edges the run
            made or withdrew (a group that refers to a notion it does not contain)
          - durationSeconds, costUsd, tokensInput, tokensCacheWrite5m,
            tokensCacheWrite1h, tokensCacheRead, tokensOutput
          - comments, problems
          - changes — a JSON object recording what happened to vertices that no longer
            exist, e.g. {"merged": [{"into": caption, "from": [captions]}], "deleted": [...]}
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.create_notion_build_run(
                g, caption, startedAt, properties, notions, notionGroups, interpretationCaptions,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_notion_build_run_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """
        Get a notion build run by caption, with its `notions` and `notionGroups` (caption
        and role), the `interpretations` it analyzed, and their counts. Read from a notion,
        the run is among `isReferredBy`; from an interpretation, `isAnalyzedBy`.
        """
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, gremlin_helpers.NOTION_RUN_LABEL)
            return gremlin_helpers.read_notion_build_run(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def update_notion_build_run(
        ctx: Context[ServerSession, AppContext],
        caption: str,
        properties: dict[str, Any] | None = None,
        newCaption: str | None = None,
        startedAt: str | None = None,
        addNotions: list[dict[str, str]] | None = None,
        addNotionGroups: list[dict[str, str]] | None = None,
        addInterpretationCaptions: list[str | dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """
        Change a notion build run, found by caption. Only what is passed changes; a null or
        empty value in `properties` clears it. The properties, and the form of `addNotions`
        / `addNotionGroups`, are those of `create_notion_build_run`; a text is replaced,
        not appended to. An edge already there (same target and role) is kept as it is.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.update_notion_build_run(
                g, caption, properties, newCaption, startedAt,
                addNotions, addNotionGroups, addInterpretationCaptions,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_notion_build_runs(
        ctx: Context[ServerSession, AppContext],
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """
        List notion build runs, newest first, each with `notionCount`, `notionGroupCount`
        and `interpretationCount`; `total` counts all runs.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.list_notion_build_runs(g, offset, limit)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_notion_build_run_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """
        Delete a notion build run by caption. Its notions, groups and interpretations stay,
        but those it created no longer count as machine-made (`list_notions` createdByRun),
        and its interpretations count as not yet taken.
        """
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, gremlin_helpers.NOTION_RUN_LABEL)
            return delete_vertex_by_id(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def create_test(
        ctx: Context[ServerSession, AppContext],
        targetType: str,
        targetCaption: str,
        testKind: str,
        tester: str,
        results: list[dict[str, str]],
        method: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """
        Record the result of testing a vertex of any type: a `test` vertex linked
        test -`tests`-> target (read from the target: `isTestedBy`). Design: theo-research
        docs/tests.md. A test is never changed afterwards; a wrong one is deleted and made anew.

        - targetType, targetCaption — the vertex tested (any type)
        - testKind — which test case, a free name on one line (e.g. `interpretation-claim`);
          one vertex may be tested by many kinds, and by one kind many times
        - tester — who tested: user:<login>, script:<script>@<run caption> or claude:<model>
        - results — one item per tested field, each field once:
          {field, verdict, reason}; verdict passed, failed or doubtful; `reason` required for
          failed and doubtful, optional for passed. A field is a property of the target's type
          by its name (`caption`, `description`, …) or its edges of one kind as
          `edges:<name as read from the target>` (`edges:isSupportedBy`), always as a whole
        - method — optional: how it was tested (skill@commit, model, effort), free text
        - note — optional: a general remark

        The server sets `createdAt`, the caption `<targetCaption> · <testKind> @ <createdAt>`,
        `snapshot` (the target's properties and edges now, JSON) and `snapshotHash`, and derives
        `testedFields`, `passedFields`, `failedFields`, `doubtfulFields` (", "-joined) and
        `testStatus` (failed if any field failed, else doubtful if any, else passed).
        If the target is deleted later the test stays, orphaned, with its snapshot.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.create_test(
                g, targetType, targetCaption, testKind, tester, results, method, note,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def get_test_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """
        Get a test by caption, with `snapshot` and `results` parsed, `target` (the live vertex:
        internal_id, type, caption; null once deleted) and `targetChanged`: whether the
        target's content differs from the snapshot now (null for an orphan). Reviews, runs and
        other tests passing by do not count as a change.
        """
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, gremlin_helpers.TEST_LABEL)
            return gremlin_helpers.read_test(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def list_tests(
        ctx: Context[ServerSession, AppContext],
        targetType: str | None = None,
        targetCaption: str | None = None,
        testKind: str | None = None,
        tester: str | None = None,
        testStatus: str | None = None,
        field: str | None = None,
        verdict: str | None = None,
        since: str | None = None,
        orphaned: bool | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """
        List tests, newest first, without snapshots and results (get_test_by_caption has them);
        each with `target`, the live target's caption (null for an orphan). `total` counts all
        that match.

        - targetType, targetCaption — tests of a vertex: the caption it has now or had when
          tested
        - testKind, tester — exact
        - testStatus — passed, failed or doubtful
        - field — only tests that tested this field; with `verdict`, those that gave it that
          verdict (e.g. field=description, verdict=failed)
        - since — ISO 8601 with a time zone: created at or after it
        - orphaned — true: only tests whose target was deleted; false: only those it still has
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.list_tests(
                g, targetType, targetCaption, testKind, tester, testStatus, field, verdict,
                since, orphaned, offset, limit,
            )
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def delete_test_by_caption(
        ctx: Context[ServerSession, AppContext],
        caption: str
    ) -> dict[str, Any]:
        """Delete a test by caption. The vertex it tested stays."""
        try:
            g = get_g(ctx)
            id = get_unique_vertex_id_by_caption(g, caption, gremlin_helpers.TEST_LABEL)
            return delete_vertex_by_id(g, id)
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def move_notion_to_group(
        ctx: Context[ServerSession, AppContext],
        notionCaption: str,
        notionGroupCaption: str,
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Move a notion to another notion group. Both are identified by caption.

        Removes any existing incoming `contains` edges from notionGroups to the notion,
        then creates a new `contains` edge from the target notionGroup to the notion.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.move_notion_to_group(g, notionCaption, notionGroupCaption, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())

    @mcp.tool()
    def change_caption(
        ctx: Context[ServerSession, AppContext],
        oldCaption: str,
        newCaption: str,
        correction: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Change entity caption.

        `correction` — {by, description}, only when this change fixes an error: it is then
          journaled on each correctable vertex it changes (correctionLog, correctedFields, …;
          theo-research docs/correctable-entities.md). `by`: user:<login>, script:<script>@<run
          caption> or claude:<model>. Leave it out for ordinary work.
        """
        try:
            g = get_g(ctx)
            return gremlin_helpers.change_caption(g, oldCaption, newCaption, journal_for(correction))
        except Exception:
            raise ToolError(traceback.format_exc())
