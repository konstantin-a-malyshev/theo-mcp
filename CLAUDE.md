# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Conventions

- Use short git commit comments.
- All Gremlin traversal code lives in [gremlin_helpers.py](src/theo_mcp_server/gremlin_helpers.py). Tools in `src/theo_mcp_server/tools/` must not build Gremlin queries inline — they should obtain `g` via `get_g(ctx)` and delegate to a helper. Prefer reusing existing helpers (e.g. `get_unique_vertex_by_caption`, `get_unique_vertex_id_by_caption`, `create_edge`, `read_vertex_with_edges`, `delete_vertex_by_id`) before writing new traversals.
- **theo-mcp is data access only, no business logic.** A tool reads, writes, links, moves or deletes what it is asked to and
  validates against the schema; it never decides that one change should cause another (withdrawing edges when an interpretation
  changes, re-marking a vertex as unprocessed, choosing which duplicate to keep). The caller that makes a change decides what else
  follows and does it with the same tools. If a caller keeps needing a sequence of calls, add a generic batch tool, not a rule.
  The server's `instructions` (server.py) say this to every client.
- Everything a process needs to continue lives in the graph, so tools and properties exist for the state callers need (e.g. the `hash` on a notionBuildRun's `analyzes` edge).

## Project

`theo-mcp-server` is a Python MCP server that exposes CRUD + edge operations against a JanusGraph (Gremlin) graph holding a domain schema of theological notions, verses, scholarly works, persons, quotations, and groups. It is invoked over stdio (default) or `streamable-http` by an MCP client (Claude Desktop, MCP Inspector, tests).

## Commands

PowerShell on Windows is the primary shell.

- Activate venv: `.\.venv\Scripts\Activate.ps1`
- Install (editable): `pip install -e .`
- Run server (console script): `theo-mcp`
- Run server (module): `python -m theo_mcp_server`
- Run all tests: `pytest` (or `pytest -s` for stdout)
- Run a single test: `pytest tests/test_server.py::test_get_verse_by_caption -s`
- MCP Inspector: `npx @modelcontextprotocol/inspector`
- Restart Claude Desktop after server changes: `.\restart-claude.ps1`
- DB backup helper: `.\backup_db.ps1`
- Create a JanusGraph index: `python scripts/create_index.py --property <key>` (dry run; `--apply` writes). It goes through the driver, not the Gremlin console — see [docs/janus-graph.md](docs/janus-graph.md).
- Move vertices between types: `python scripts/retype_vertices.py --from <type> --to <type>` (dry run; `--apply` writes).

The integration tests in [tests/test_server.py](tests/test_server.py) spawn the server via `python -m theo_mcp_server` using `.venv\Scripts\python.exe` — they require the venv at `.venv\` and a running Gremlin endpoint.

## Configuration

Read from environment (via `python-dotenv`, so a `.env` at repo root is honored). See [config.py](src/theo_mcp_server/config.py):

- `GREMLIN_URL` (default `ws://localhost:8182/gremlin`)
- `GREMLIN_TRAVERSAL_SOURCE` (default `g`)
- `GREMLIN_USERNAME`, `GREMLIN_PASSWORD`
- `MCP_TRANSPORT` — `stdio` (default) or `streamable-http`
- `BACKUP_DIR` — absolute path to an existing directory for the graph backup (no default)
- `BACKUP_EXCLUDED_VERTEX_LABELS` — comma-separated vertex labels to leave out (empty = `verse, receptionPassage`)
- `BACKUP_EXCLUDED_EDGE_LABELS` — comma-separated edge labels to leave out (empty = `next`)

## Architecture

Entry point [\_\_main\_\_.py](src/theo_mcp_server/__main__.py) calls `app.run(transport=…)` on the `FastMCP` app built in [server.py](src/theo_mcp_server/server.py). `create_mcp()` wires the lifespan and registers tool groups in order: graph → diagram → backup.

The Gremlin connection is opened **once per server lifecycle** by `app_lifespan` in [gremlin_client.py](src/theo_mcp_server/gremlin_client.py), which yields an `AppContext(connection, g)` where `g` is a `GraphTraversalSource`. Tools obtain `g` via `get_g(ctx)` from `ctx.request_context.lifespan_context`. There is also `get_g_for_tests()` that opens an independent connection for direct (non-MCP) tests like [tests/test_gremlin.py](tests/test_gremlin.py).

Schema (vertex labels, allowed/required props, edge labels) is centralized in [schema.py](src/theo_mcp_server/schema.py). All user-supplied labels and properties flow through [validation.py](src/theo_mcp_server/validation.py) (`normalize_label`, `normalize_edge_label`, `validate_and_fix_properties`) before reaching Gremlin. Label inputs are case-insensitive; canonical forms are defined by `LABELS_CANON`.

The vertex type `book` was renamed to `scholarlyWork` (a modern academic study of the Bible); `receptionWork` + `receptionPassage` (pre-critical reception of Scripture) exist alongside it, and `biblicalBook` is still planned. The *properties* named `book` on `quotation` (the work a quotation comes from) and on `verse` (the biblical book, next to `bookShort`) keep that name — renaming them means migrating vertex data, not just code. `scripts/retype_vertices.py` moves existing vertices between types.

The reception types are documented in [docs/reception-schema.md](docs/reception-schema.md): what each property means, which ones come from biblIndex and which stay empty until the work is matched to the normalized corpus. Two rules carry the design: `corpusPath` (path of the work's file from the corpus root) is what proves the link to the text is established, and the locus as the source prints it (`edition` + `locus*`/`page*`/`line*`) is kept apart from `ctsUrn` + `ctsUrnStatus`, the resolved pointer — an unresolved passage must not pass for a resolved one. `tlgAuthorId` on `receptionWork` is temporary, duplicated from the author for bulk corpus matching. `corpusLocator` on `receptionWork` says how the passages' printed-edition coordinates are read in the corpus file; its format is theo-research's `docs/corpus-locator.md`, and the server checks only that it is a JSON object (stored compact) — do not encode that format here. `locusLevels` on a passage names the biblIndex levels its dotted `locusStart` holds (`chapter.paragraph`), which the dotted string alone loses. Authors are `person` vertices (`receptionWork -writtenBy-> person`) whose hand-made `shortName` (from `scripts/data/biblindex-author-short-names.csv`) prefixes every `receptionPassage` caption; after changing a `shortName` in the graph, `scripts/import_biblindex.py --update-captions --apply` brings the captions in line. biblIndex's own attribution errors are corrected in `scripts/data/biblindex-work-authors.csv` (+ `extra-authors.csv` for authors it lacks), never by editing `writtenBy` edges by hand — the import would put the source's edges back.

`receptionPassageAnalysis -analyzes-> receptionPassage` records one classification of a passage against theo-research's `classifications/reception-passages.md`: one property per dimension (`R.wording` → `rWording`; several values `"; "`-joined in the given order, since the first is the main one), plus `analyst` (`human:<name>` or `ai:<agent>; model=<id>[; skill=<name>@<commit>][; effort=<level>]`) and `classificationVersion`. A dimension the analyst could not apply carries a failure marker instead of a value (`!no-fit`, `!undecided[a|b]`, `!ill-posed`, `!insufficient-text`); the reason goes into `analystNotes`. The server does not know the classification, which changes often: [reception_classification.py](src/theo_mcp_server/reception_classification.py) checks only the form of dimension ids, values and markers, and any property of the form `rSomeName` / `cSomeName` is accepted on this type. Do not add a hardcoded list of dimensions or parse the classification file — the user decided to trust the analyst until the classification settles, then revisit a strict YAML schema.

`receptionPassageAnalysisRun -contains-> receptionPassageAnalysis` is one batch run of analyses (selection criteria, cost, duration, comments, problems), written by theo-research's `run_analysis.py`. An analysis belongs to at most one run. The run's cost and tokens include failed sessions, so they are stored, not summed from the analyses. `receptionPassageAnalysisRun -failedOn-> receptionPassage` records that the run got no storable analysis of the passage, in the edge properties `failureKind` / `failureReason`. Those and the `role` of a notionBuildRun's edges are the graph's only edge properties, which is why the backup writes `properties` on the edge records that have any.

`interpretation` is one reading of a verse or verse group, shared by every writer who reads it alike (a `notion`, by contrast, is an idea not bound to a verse, and `notion -isSupportedBy / isChallengedBy-> interpretation` ties ideas to the readings). Its edges reuse existing labels: `-refersTo->` verse/verseGroup; to a receptionPassageAnalysis `-isSupportedBy->` (the author holds it), `-isChallengedBy->` (rejects it) or `-refersTo->` (only reports it); `-isSupportedBy->` person (the one known holder). The caption names no holder: holders are edges. `interpretationBuildRun` is one batch run of theo-research's `build_interpretations.py`, which turns the meanings of analyses (`referenceExegesis`) into interpretations, with edges the graph already has: `-refersTo->` interpretation (made or given more meanings; counted in `interpretationsCreated` / `interpretationsExtended`; `personsCreated` for the holders it added), `-analyzes->` receptionPassageAnalysis. It deliberately does not use `contains`, which the notion trees read as notion-group membership. Both types were notions and notionBuildRuns until 2026-12-11 (moved with `scripts/retype_vertices.py`). `list_reception_passage_analyses` filters by verse range like `list_reception_passages` (`startVerseCaption` / `endVerseCaption`, through verse groups unless switched off) and `latestOnly` keeps the newest analysis of each passage; both share `_resolve_verse_range`. `withInterpretationBuildRun=false` keeps the analyses no interpretationBuildRun analyzes (applied after `latestOnly`): what theo-research's nightly `build_new_interpretations.py` takes.

`notionBuildRun` is one run of theo-research's `build_notions.py` (plan: its `docs/build-notions.md`), which builds notions out of interpretations; the runs are the notions' history in the graph. `-refersTo->` notion / notionGroup with an edge property `role` (what the run did; one edge per target and role), `-analyzes->` interpretation (taken by the run). A notion is machine-made — the script may rewrite or delete it — exactly when some run `-refersTo{role: created}->` it (`list_notions(createdByRun=true)`); deleting a run therefore turns its notions into hand-made ones. `changes` (JSON text) records what happened to vertices that no longer exist. `list_interpretations(withNotionBuildRun=false)` is what the script has still to take. `notionGroup` has a `description`.

Correctable vertices (`CORRECTABLE_LABELS` in schema.py; design: theo-research's `docs/correctable-entities.md`) carry `createdAt` (set by `create_vertex`) and `createdBy` (the create tools' `createdBy`), and a journal of corrections: `correctionLog` (append-only Markdown), `correctionCount`, `correctedFields`, `correctedAt`, `correctedBy`. A correction is a change the caller declares a fix by passing `correction: {by, description}`; the server never decides it. The tools that change vertices or edges take it and hand a `Journal` ([corrections.py](src/theo_mcp_server/corrections.py)) to the helper, which notes what actually changed (properties by name, edges as `edges:<name as seen from that vertex>` with `+`/`-`/`~` lines, at both correctable ends; service fields and edges from runs are left out) and calls `journal.write(g)` once at the end: one entry per changed vertex. These seven properties are refused in `properties` (`validate_and_fix_properties`).

`test -tests-> <any vertex>` records one testing of a vertex (design: theo-research's `docs/tests.md`): `testKind` (the test case, free name), `tester` (actor), `method`, `note`, and `results` (JSON `[{field, verdict, reason}]`, verdict passed / failed / doubtful, a reason required for the last two; a field is a property name or `edges:<name as read from the target>`, always whole). The server sets `createdAt`, the caption `<targetCaption> · <testKind> @ <createdAt>`, `targetType` / `targetCaption`, `snapshot` (the target's properties and edges, JSON; other tests' edges and `correctionLog` left out) and `snapshotHash` (sha256 of the content: correction fields, the type's service fields and edges from runs and tests left out, so `get_test_by_caption` can say `targetChanged`), and derives `testedFields` / `passedFields` / `failedFields` / `doubtfulFields` and `testStatus`. A test is never updated and not correctable. The `tests` edge is made by `create_test` alone: `create_edge`, `move_relationships` and `delete_relationships` refuse it (`PROTECTED_EDGE_LABELS`); `merge_vertices` carries it to the vertex kept. A deleted target leaves its tests orphaned (`list_tests(orphaned=true)`).

`merge_vertices` (notions, interpretations, notion groups), `move_relationships` and `delete_relationships` edit edges in bulk. The first two copy edges with their properties and remove the originals only afterwards — they are not one transaction, but a failed call loses nothing and can be repeated. Two edges are the same only if their properties are equal too, so a merge keeps both the `created` and the `linked` edge of one run.

Tool implementations live in [src/theo_mcp_server/tools/](src/theo_mcp_server/tools):

- `graph.py` — all graph MCP tools: CRUD for notions/notionGroups/verses/verseGroups/quotations/scholarlyWorks/receptionWorks/receptionPassages/receptionPassageAnalyses/analysis runs/persons, relationships, search, trees, caption rename, reception passage listing (by verse range and/or work, optionally excluding exact `refersTo` targets, filtered by the work's `corpusPath` and by the absence of an analysis by an analyst and/or under a classification version).
- `diagram.py` — Graphviz-based SVG diagram generation (`create_diagram_by_captions`, `change_caption`). Depends on the `graphviz` Python package and the system `dot` binary being on PATH.
- `backup.py` — `create_graph_backup`, the JSON export of the whole graph. Serialization and file writing live in [backup.py](src/theo_mcp_server/backup.py) (module, not the tool file); the Gremlin reads are `export_vertices_by_type` / `export_edges_for_types` in `gremlin_helpers.py`.

`export_edges_for_types` makes **three** passes, not two: outgoing edges of exported vertices, incoming ones from non-exported sources, and edges between two non-exported vertices (`verse -isParallelTo-> verse`). Dropping the third pass silently loses edges that no import can rebuild. Excluded edge labels (`next` by default) must be filtered inside the traversal — `next` is one edge per verse (~37k) and would otherwise cross the wire only to be discarded. The same holds for the excluded edge *shapes* (`DEFAULT_EXCLUDED_EDGE_TRIPLES_BY_TYPE`, resolved by `resolve_excluded_edge_triples`): edges an excluded vertex type's own import re-creates, matched as `(source type, label, target type)`. Never widen this to "any edge touching an excluded type" — that would drop the hand-made `notion -refersTo-> verse` links and `verse -isParallelTo-> verse`, which no import can rebuild.

### Backup determinism

The backup overwrites the same files on every run because the target directory is a git repository — the diff between two runs is the point. Anything that breaks byte-for-byte stability breaks the feature: keep vertices sorted by `id`, edges sorted by `(source id, target id, edge label)`, multi-valued properties sorted, `json.dumps(..., sort_keys=True, ensure_ascii=False, indent=2)`, files written as **bytes** (text mode would emit CRLF on Windows), and no timestamps outside `manifest.json`. All reads complete before the first write, so a failed traversal never leaves a half-updated backup.

Shared Gremlin query/transformation logic is in [gremlin_helpers.py](src/theo_mcp_server/gremlin_helpers.py) (e.g., `create_vertex_and_connect_by_captions`, `read_vertex_with_edges`, `build_notion_groups_tree`, `flatten_value_map`, `filter_direct_relationships` / `filter_backward_relationships`, `reverse_backward_relationship_keys`). Edits to vertex/edge behavior should typically go here rather than being duplicated across tool modules.

### Identity convention

Each vertex has a domain **property** named `id` that is the public identifier returned to callers. JanusGraph's internal vertex id is also surfaced as `internal_id` in responses for debugging. Caption lookups can be ambiguous; tools accept an optional `label` to disambiguate or fall back to `id`.

### Edge label duality

The schema historically used both `isSupportedBy`/`supportedBy` and `isChallengedBy`/`challengedBy`. The canonical set in `ALLOWED_EDGE_LABELS` uses the `is…By` forms; `normalize_edge_label` maps the alternates. When building queries that traverse "backward" edges, use the `filter_backward_relationships` / `reverse_backward_relationship_keys` helpers so the public API stays directionally consistent.

## Notes

- `gremlinpython` is pinned to `3.7.3` to match the target JanusGraph/TinkerPop version. Bump deliberately — protocol mismatches surface as opaque errors.
- JanusGraph does not index vertex labels, so `hasLabel(...)` degrades into a scan. Select vertices with `has("type", ...)` (or `has("type", P.within([...]))`) in any traversal that is not already narrowed by an indexed property such as `caption`.
- Inside `project(...)`, a `by()` traversal that yields nothing silently drops the **entire row**. Wrap property reads in `coalesce`, e.g. `.by(__.coalesce(__.values("caption"), __.constant("")))` — otherwise a vertex missing that property makes its rows disappear with no error.
- In `gremlin_python`, the traversal step for fetching element ids is `.id_()` (trailing underscore), not `.id()`. `.id` is a property on `GraphTraversal`, so calling `.id()` raises `TypeError: 'GraphTraversal' object is not callable`. Always use `.id_()`.
- Avoid returning full `Vertex` / `Edge` objects from `gremlin_python` 3.7.3 against JanusGraph — the GraphBinaryV1 reader has no handler for `DataType.custom` (0x00) and crashes with `KeyError: <DataType.custom: 0>` when JanusGraph attaches custom-typed property metadata (e.g. `RelationIdentifier`). For existence checks use `is_vertex_existing_by_caption` / `is_vertex_existing_by_id` in [gremlin_helpers.py](src/theo_mcp_server/gremlin_helpers.py); for other reads project to primitives via `valueMap`, `elementMap`, `id_()`, or `project(...)`.
- The server uses `FastMCP(..., json_response=True)`, so tools should return JSON-serializable dicts/lists; image tools return MCP image content directly.
- A composite index answers `within(...)` as one lookup per value, and on this deployment each costs ~0.4 s — 51 values take 21 s. A scan behind `has("type", ...)` is ~3 s for the whole 38k vertices, flat. So a *range* over an indexed numeric property (`importIndex`) belongs in `P.between`, not in a `within` list of every value, past a handful of values. Walking edges beats both where a chain exists: `list_reception_passages` collects its verses along `next` and falls back to the `P.between` scan only if the walk does not yield exactly the range's `importIndex` values.
- Interrupting a traversal breaks the **whole** graph, not just that query: BerkeleyJE answers the `InterruptedException` of a timed-out traversal by invalidating its environment, and every later request then fails with `Could not start new transaction` / `Environment is invalid and must be closed` until the Gremlin server is restarted. Nothing is lost (the data on disk is intact), but a query heavy enough to hit the server's evaluation timeout costs a restart — a range over the whole Psalter did. Guard such tools with a refusal on the client side, as `MAX_VERSE_RANGE` does. For the same reason `list_reception_passages` without criteria neither sorts nor counts: there are over 70k passages.
- Manual test recipes (curl/Inspector flows) are in [tests/manual-tests.md](tests/manual-tests.md).
