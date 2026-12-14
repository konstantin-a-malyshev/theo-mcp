# Reception types: `receptionWork`, `receptionPassage`, `receptionPassageAnalysis`

Two vertex types for the pre-critical reception of Scripture: a work that receives
Scripture (patristic, rabbinic, medieval — any author read as a witness of
reception rather than as modern scholarship) and a passage of such a work that
quotes Scripture or alludes to it.

```
receptionWork -contains-> receptionPassage -refersTo-> verse | verseGroup
receptionWork -writtenBy-> person
```

No new edge labels: `contains`, `refersTo` and `writtenBy` already exist. The
author is a `person` — see [below](#person-the-author).

The three sibling types are `scholarlyWork` (modern academic study of the Bible,
holding `quotation` vertices), `receptionWork` (this document) and the planned
`biblicalBook`.

## The point of the field set

The task these fields have to solve is: given a passage, find it quickly in the
normalized corpus (`NORMALIZED_CORPUS_DIR`, format in
`corpus-normalization/docs/format.md`). That is harder than it looks, and the
field set is shaped by four facts about the first source, biblIndex:

1. biblIndex knows TLG only at the **author** level (`tlgId`, filled for 102 of
   437 authors, 70 of which exist in the corpus). There is no TLG work number, so
   the work-to-corpus link has to be built separately, by hand or semi-automatically.
2. Its locus is tied to a **printed edition**, not to the logical structure:
   page and line are filled for 99% of rows, while book/chapter/paragraph are
   filled for 38%/31%/25%, and a third of the rows carry nothing but page+line.
3. The editions often differ from the corpus ones (biblIndex cites GCS4 for
   Origen's commentary on John, the corpus is set from Blanc's SC 120/157/222),
   so page and line numbers frequently do not transfer at all. 874 distinct
   editions appear in the export.
4. There is no text: `content` is filled in 22 rows out of 72 466.

Hence two rules:

- **`corpusPath` is the proof of resolution.** It holds the path of the work's
  file from the corpus root, e.g.
  `tlg2042_ORIGENES/tlg2042.005_Commentarii_in_evangelium_Joannis_(lib._1,_2,_4,_5,_6,_10,_13)/tlg2042.005_Commentarii_in_evangelium_Joannis_(lib._1,_2,_4,_5,_6,_10,_13).xml`.
  It cannot be derived from the URN — the title segment comes from the TLG canon
  through filename sanitisation — so it is stored, with forward slashes (a
  backslash is an escape character in the backup JSON, in Gremlin strings and in
  regexes). Empty `corpusPath` means the work is not matched yet; that emptiness
  is the status, no extra flag needed.

  A work whose text the corpus splits over several files (Origen's commentary on
  John is `tlg2042.005` + `tlg2042.079`; a biblIndex group such as Gregory of
  Nazianzus, *Orationes 27–31*, is five files) lists every path, separated by
  `"; "`, in the order of the work (books, orations), and `ctsUrn` lists the
  files' URNs in the same order and separator — the n-th URN belongs to the n-th
  path. The separator is the one `language` uses; it cannot occur inside a path,
  because a `;` is never part of a canon title.
- **The locus as printed stays apart from the resolved pointer.** `edition` +
  `locus*`/`page*`/`subpage*`/`line*` is what the source said; `ctsUrn` +
  `ctsUrnStatus` is where it actually lands in the corpus. Merging them would
  make unresolved passages look resolved.

## `receptionWork`

| property | type | from biblIndex | notes |
|---|---|---|---|
| `caption` | str, required | — | identity in the graph, e.g. `Origen. Commentarii in Iohannem` |
| `title` | str | `name` | title as given |
| `titleLatin` | str | `latinName` (100%) | the scholarly standard for identifying a work |
| `abbreviation` | str | `abbreviation` (54%) | sigla, e.g. `IO.COM`; appears in `citation` |
| `language` | str | `transmissionLanguages` | `grc`, `la`, `syc`, `cop`; several separated by `"; "` |
| `ctsUrn` | str | — | work level, e.g. `urn:cts:greekLit:tlg2042.tlg005`. **Read from the file's `<idno type="CTS-URN">`, never guessed**. Several, separated by `"; "`, when `corpusPath` lists several files |
| `tlgAuthorId` | str | `tlgId` of the author | padded with the prefix: `tlg2042`, `tlg0645` — the form that prefixes both the corpus folder and the URN. **Temporary**: denormalised from the author so bulk matching need not walk edges; the source of truth moves to `person` once it carries fields |
| `corpusPath` | str | — | see above |
| `corpusLocator` | str (JSON object) | — | how the passages' printed-edition coordinates (`edition`, `locus*`, `page*`, `subpage*`, `line*`) are read in the `corpusPath` file: whether the pages are the file's, which volume, from where a line counts, which of the file's divisions each biblIndex locus level is. Format and vocabulary: theo-research `docs/corpus-locator.md`. The server checks only that it is a JSON object, and stores it as compact JSON; accepted as an object or a string. Returned in the `receptionWork` summary of every passage |
| `clavis` | str | `clavisNumbers` (92%) | e.g. `CPG5208`, an external authority id |
| `dateNotBefore` | int | from the author | reception cannot be ordered in time without it |
| `dateNotAfter` | int | from the author | |
| `fragmentary` | bool | `fragment` | survives only in fragments, which limits what a locus can mean |
| `source` | str | `biblindex` | |
| `sourceId` | str | `id` | |
| `sourceKey` | str | `biblindex:{id}` | identity for re-import, like a passage's — a caption may be renamed by hand, a source key may not |
| `sourceUrl` | str | `iri` | |
| `note` | str | `description` (14%) | |

Deliberately absent: `quotations_count` and the other counters (derivable from the
graph, and stale the moment they are written), `native` (a boolean of unclear
meaning, not a language), `keywords` (always `John` in this export), and `edition`
— a work has several editions in biblIndex while a passage has one, so edition
belongs to the passage.

## `person` (the author)

Every biblIndex author is a `person`, linked as `receptionWork -writtenBy-> person`
(437 authors; 2401 works with one author each, one with two).

| property | type | from biblIndex | notes |
|---|---|---|---|
| `caption` | str, required | `name` | `Cyril of Alexandria`, `Athanasius of Alexandria (Ps.-)` |
| `shortName` | str | — | hand-made, prefixes every passage caption: `Cyril of Alexandria`, `Ps.-Athanasius`, `Chrysostom (?)` |
| `nameLatin` | str | `latinName` | |
| `abbreviation` | str | `abbreviation` (216 of 437) | sigla, e.g. `CYR-ALE` |
| `source` / `sourceId` / `sourceKey` / `sourceUrl` | str | `biblindex` / `id` / `biblindex:{id}` / `iri` | as on a work |

`shortName` comes from `scripts/data/biblindex-author-short-names.csv`, written by
hand: the English names run up to 62 characters (`Anonymous (author of the
Itinerary from Bordeaux to Jerusalem)`), the sigla exist for half the authors only
and are unreadable without a key. The conventions of the table:

- the usual scholarly short form, bare where the corpus has no other bearer of the
  name (`Origen`, `Chrysostom`, `Athanasius`, `Basil`), with the see where it has
  (`Cyril of Alexandria` / `Cyril of Jerusalem`); `Constantinople` and, in long
  names, `Alexandria` are cut to `Const.` / `Alex.`;
- biblIndex's attribution markers become `Ps.-` in front (`Ps.-Athanasius`) and
  `(?)` behind (`Origen (?)`), so the genuine author and the doubtful attributions
  stay apart;
- anonymous authors as `Anon.` plus what identifies them (`Anon. liturg.`,
  `Anon. Catenae NT`), or the name scholarship uses (`Physiologus`, `Bordeaux Pilgrim`);
- biblIndex's English slips are corrected where its Latin name is unambiguous: its
  `Leo of Byzantium` is `Leontius Byzantinus`, its `Simesios of Cyrene` is Synesius.

**Correcting biblIndex's attribution.** biblIndex sometimes files a work under the
wrong author, and its author records can conflate two people. Two more tables fix
that without touching the export:

- `scripts/data/biblindex-work-authors.csv` (`work_id,author_ids,title,note`)
  replaces the authors of a work. The import then links `writtenBy` to the corrected
  person, drops the edge to the wrong one, and recomputes the fields a work takes
  from its author — caption, `tlgAuthorId`, `dateNotBefore`/`dateNotAfter`.
- `scripts/data/extra-authors.csv` (`id,name,latinName,shortName,tlgId,note`) holds
  authors biblIndex does not have. Their ids are words, their persons carry
  `source = manual` and `sourceKey = manual:<id>`.

The one case so far: biblIndex's author 325, *Dionysius the Areopagite (?)*,
mixes the Areopagite corpus (CPG 6600–6602, 33 passages; TLG 2798, which is what
its `tlgId` says) with three dubia of Dionysius of Alexandria (CPG 1584.2, 1586,
1603; 16 passages), and author 31, Dionysius of Alexandria, has the Areopagite's
letters (CPG 6604–6613). The dubia now belong to the manual person *Dionysius of
Alexandria (?)* (`Dionysius of Alex. (?)`, `tlgAuthorId` tlg2952, no dating — an
author's life does not bound a work that may not be his), the letters to 325, whose
`shortName` is `Ps.-Dionysius`. Its `caption` and `nameLatin` stay biblIndex's
verbatim, inconsistent as they are.

Once a person is in the graph, its `shortName` there is the one that counts: the
import reads it back instead of the table, so a correction made in the graph
survives a re-run, and `import_biblindex.py --update-captions` rewrites the passage
captions after such a change.

The rest of the author metadata — `pinakesUrl`, `wikidataUrl`, `bnfUrl`, `cerlUrl`,
life dates, `saint`/`blessed`, the biographical note, the TLG number — is not on
`person` yet; until it is, `dateNotBefore`/`dateNotAfter` and `tlgAuthorId` stay on
the work.

## `receptionPassage`

**Identity**

| property | type | from biblIndex | notes |
|---|---|---|---|
| `caption` | str, required | composed | `<author shortName> [<work sigla>] <locus> — <reference> (bi:<id>)`, e.g. `Cyril of Alexandria [IO.COM] 1.4 p.86 l.25 — Jn 8:21 (bi:1608701)` |
| `sourceKey` | str | `biblindex:{quotation_id}` | identity for re-import and deduplication |

The source id belongs in the caption as well: captions must be unique
(`create_vertex` refuses a duplicate), and the same locus with the same reference
does occur more than once (`reference which occurs several times`, 1158 rows).
`sourceKey` has a composite JanusGraph index, `bySourceKey` (created October 2026,
ENABLED) — without it every re-import row would scan the graph. See
`scripts/create_index.py` and `docs/janus-graph.md`.

**Locus as the source prints it**

| property | type | from biblIndex |
|---|---|---|
| `edition` / `editionName` | str | `edition` / `edition_name`, e.g. `SC130` |
| `locusStart` / `locusEnd` | str | logical path, dotted: `OS.1.4`, `1.1`, or empty |
| `locusLevels` | str | which of `pos_*_book`/`chapter`/`paragraph` the path holds, dotted, in that order: `chapter.paragraph` for `16.38`. The end's levels are the start's or none (true of the whole export) |
| `pageStart` / `pageEnd` | int | `pos_*_page` (99%) |
| `subpageStart` / `subpageEnd` | str | `pos_*_subpage` — column, e.g. `A` of PL col. 312A (19%) |
| `lineStart` / `lineEnd` | int | `pos_*_line` (99% / 86%) |
| `citation` | str | `position`, verbatim: `[SERM.] OS.1.4 (p.86, l.25) - OS.1.4 (p.86, l.26)` |

The twelve `pos_start_*`/`pos_end_*` columns are folded into two dotted `locus*`
properties: more than a dozen different level combinations occur in the data, so
one column per level would leave two thirds of every row empty. A dotted path is
also how classicists cite, and it supports prefix search
(`TextP.startingWith("3.")` finds book 3). The cost is that chapters cannot be
sorted numerically, and that the empty levels are dropped: `16.38` may be
chapter.paragraph or book.paragraph, and 44 of the works matched to the corpus mix
such forms. `locusLevels` keeps the level names, which is what a `corpusLocator`
maps onto the file's divisions.

**Resolved pointer into the corpus**

| property | type | notes |
|---|---|---|
| `ctsUrn` | str | full URN with passage and range, e.g. `urn:cts:greekLit:tlg2042.tlg005:1.4.25-1.4.26` |
| `ctsUrnStatus` | str | `exact`, `approximate`, `unresolved` |

`approximate` means it resolved to a chapter or section but not to a line — which
will be the normal case. Strict CTS has a version slot between work and passage
(`tlg0645.tlg001.goodspeed-grc1:2.1`); the corpus does not use it because it holds
one edition per work. When a second edition of the same work appears, page and
line numbers will mean different things under the same URN, and the slot will have
to be filled.

**The biblical reference as the source states it**

| property | type | from biblIndex | notes |
|---|---|---|---|
| `reference` | str | `reference` | `Jn 8:21` — the same format as a `verse` caption, and all abbreviations in the export are inside the 77 the server knows |
| `referenceSystem` | str | `bible` | `JB` (54 507), `NTG` (11 892), `Vg` (6053), `NTS`, `RST`. Formal for John, decisive for Psalms and Daniel, where LXX/Vg and MT/RST numbering diverge |
| `referenceType` | str | mapped | `quotation`, `allusion`, `lemma`, `paraphrase` |
| `certainty` | str | mapped | `certain`, `uncertain` |
| `verificationStatus` | str | `verification_status` | `checked` (40 345), `unchecked` (32 030), `error` (60) |
| `sourceTags` | str | `quotation_types`, verbatim | the source's own vocabulary, separated by `"; "` |

The structured `start_*`/`end_*` columns are not stored: the range is expressed by
the `refersTo` edge to a `verse` or a `verseGroup` (10% of rows are ranges, 7450
of them; none crosses a book boundary).

`quotation_types` mixes at least four orthogonal axes — kind of reference,
certainty, biblical text version (`Vetus Latina`, `Theodotion`, `Aquila`) and
synoptic parallels — and 60% of its mass is undocumented typographic sigla: `<`
(14 061), `]` (5021), `>` (4030), `/` (2971), `(`, `)`, `[`. So the normalised
properties are filled from the labels whose meaning is known, and `sourceTags`
keeps everything verbatim. Mapping the sigla by guesswork would put fiction into
the data; they can be re-derived from `sourceTags` once the legend is known.

**Text**

| property | type | notes |
|---|---|---|
| `textOriginal` | str | not in biblIndex, to be added |
| `textLanguage` | str | `grc`, `la`; defaults to the work's language |
| `textNormalized` | str | accent-folded, hyphenation removed — the key for finding the passage in the corpus when the locus does not resolve, which is most of the time |
| `textEn` / `textRu` / `textDe` | str | translations |

Flat translation fields are enough for three or four languages. If more arrive, or
if the translator and the edition of the translation have to be recorded, a
separate `translation` vertex becomes the honest model.

**Provenance and notes**

| property | type | from biblIndex |
|---|---|---|
| `attributedTo` | str | `quoted_author` (515 rows) — the earlier author this passage is reported to quote; the chains of transmission |
| `source` / `sourceId` | str | `biblindex` / `quotation_id` |
| `note` | str | `description` (4%) |

## `receptionPassageAnalysis`

The result of classifying one `receptionPassage` against the classification of
reception passages, which lives in theo-research
(`classifications/reception-passages.md`) and is applied by its
`refine-reception-classification` skill.

```
receptionPassageAnalysis -analyzes-> receptionPassage
```

A passage may carry any number of analyses: by different analysts, under
different versions of the classification. An analysis is a record of one act of
classification, so a re-analysis is a new vertex, never an overwrite; the update
tool is for corrections. Tools: `create_` / `get_..._by_caption` / `update_` /
`delete_..._by_caption` `reception_passage_analysis`, and
`list_reception_passage_analyses` (by passage, analyst, version).
The passages still to be analysed come from
`list_reception_passages(notAnalyzedBy=..., notAnalyzedUnderVersion=...)`.

| Property | Meaning |
|---|---|
| `caption` | `<passage caption> @ <createdAt>`, made by the server |
| `createdAt` | when the analysis was stored, set by the server: ISO 8601 in UTC to the second, `2026-12-03T14:05:00Z` (see the correctable vertices in theo-research's `docs/correctable-entities.md`) |
| `analyst` | who made it (format below) |
| `classificationVersion` | the version of the classification applied, `0.4` |
| one property per dimension | `R.wording` → `rWording`, `C.opponent-identified-by` → `cOpponentIdentifiedBy` |
| `textBefore` | the text preceding the passage, for context |
| `textPassage` | the text of the passage with its reference to Scripture |
| `textAfter` | the text following the passage, for context |
| `translationEn` | one English translation of the three texts above, the passage marked off as `▶ … ◀` |
| `translationRu` | the same translation in Russian, with the same `▶ … ◀` pair |
| `tokensInput` | optional, integer: input tokens read without the cache (API `input_tokens`) |
| `tokensCacheWrite5m` | optional, integer: input tokens written to the cache for 5 minutes (API `cache_creation.ephemeral_5m_input_tokens`) |
| `tokensCacheWrite1h` | optional, integer: input tokens written to the cache for 1 hour (API `cache_creation.ephemeral_1h_input_tokens`) |
| `tokensCacheRead` | optional, integer: input tokens read from the cache (API `cache_read_input_tokens`) |
| `tokensOutput` | optional, integer: output tokens, thinking included (API `output_tokens`) |
| `durationSeconds` | optional, float: time the analysis took in seconds, e.g. `1.1` |
| `costUsd` | optional, float: the price of those tokens in US dollars, as the agent's client works it out from its own price list (Claude Code: `total_cost_usd`), e.g. `1.4361`. The token counts stay the primary record: prices change, and the price can be worked out again from them |
| `referencePurpose` | short: what the author refers to Scripture for here |
| `contextPurpose` | short: what the surrounding argument unit is doing |
| `contextQuestion` | short: the implied question the unit answers |
| `contextAnswer` | short: the unit's answer to it |
| `contextRejectedAnswer` | short: the implied alternative answer the unit refutes |
| `referenceExegesis` | the meanings the passage draws from Scripture that are not evident from the text itself, one per line; `—` if none |
| `strainedDimensions` | dimension ids whose value fits only with strain (`~` in the skill) |
| `opponents` | the individual opponents, `<family or kind>: <name>`, `"; "`-separated — the classification records only families and leaves the persons to the analysis |
| `evidence` | the lines and words each value rests on, one line per dimension |
| `analystNotes` | the analyst's own remarks: why a dimension failed, which dimensions or values should be reworked, doubts about the text |
| `reviewStatus` | `unreviewed` (the default, set by the server), `accepted` or `rejected`: a person's verdict on the analysis. `list_reception_passage_analyses(reviewStatus=...)` selects by it. A rejected analysis is not put back into the queue of passages to analyse: it needs a procedure of its own |
| `reviewer` | the person who reviewed the analysis; required with `accepted` / `rejected` |
| `reviewedAt` | when the verdict was given, in the form of `createdAt`; defaults to now when a verdict is set |
| `reviewNote` | the reviewer's comment: why the analysis was accepted or rejected, what is wrong with it, or what was checked |

`reviewer`, `reviewedAt` and `reviewNote` may be set at any status, and a change of status does not drop
them. Analyses made before the field existed carry none and count as `unreviewed`.

The five text fields record what the analyst actually read: where the passage
and its context begin and end is the analyst's decision, so they belong to the
analysis, not to the passage (whose `textOriginal` and `textEn` stay as they
are). All five are optional. `translationEn` and `translationRu` must each contain
exactly one non-empty `▶ … ◀` pair: easy to see in plain text, and unlike brackets not among the
editorial signs of text editions.

The tokens are recorded by kind, not as one total, because each kind is priced
differently (a cache read costs a fraction of plain input, a 1-hour cache write
more than a 5-minute one, output most of all); the price of an analysis is then
the sum of each count times its rate for the model named in `analyst`.

The five reading fields are the skill's "Прочтение" (the purpose of the
reference and of its context; Gadamer's question, answer and rejected
alternative), stored apart so that they can be read and compared across
passages without parsing free text.

**Dimension values.** A dimension holds one value id or several, joined with
`"; "` *in the order given*, because the first is the main one — a
multi-valued property would lose that order (and the backup sorts
multi-valued properties). `n/a` means the dimension's `Applies when` failed; an
empty dimension means it was not decided. The tools take dimensions keyed by
their classification ids (`{"R.wording": "recast", "R.function": ["naming",
"proof"]}`) and return every dimension as a list, R before C, alphabetically.

**Failure markers.** Any dimension can record that the analyst could not apply
it, with a marker in place of a value:

| Marker | Meaning |
|---|---|
| `!no-fit` | the dimension applies, but the classification lacks a value that fits (`✗`) |
| `!undecided[a\|b]` | the analyst could not choose between the values listed, at least two |
| `!ill-posed` | the question or the definitions of the dimension do not work for this passage |
| `!insufficient-text` | the text at hand — cut context, unlocated or damaged passage — does not allow a decision |

Markers may follow values, at most one of each kind:
`exegesis; !undecided[polemic|doctrinal]`. A candidate of `!undecided` cannot be
assigned at the same time, and `n/a` stands alone. The `!` prefix keeps markers
apart from value ids, which are kebab-case.

The server keeps `failedDimensions`, the ids of the dimensions carrying a
marker, as a property of its own, recomputed on every change of the
dimensions; `list_reception_passage_analyses(withFailures=true)` selects the
analyses that have one. The reason for a failure goes into `analystNotes`: together they
are the material for the next revision of the classification.

**Analyst.** One reference field, not split, in one of two forms:

- `human:<name>` — `human:Jane Doe`;
- `ai:<agent>; model=<model id>[; skill=<skill name>@<skill version>][; effort=<level>][; skillDate=<YYYY-MM-DD>]` —
  `ai:claude-code; model=claude-opus-5-5; skill=refine-reception-classification@795ca95; skillDate=2026-12-01`.
  `skillDate` is the date of the commit named by the skill version; it comes last, so that
  substring searches by skill version and effort stay as they were.
  The model id is the exact one, version included. Skills carry no version
  number, so the skill version is the short git commit of the skill's folder
  (`git log -1 --format=%h -- skills/refine-reception-classification`), with
  `+dirty` appended if the skill had uncommitted changes. Leave out `skill=` when
  no skill drove the analysis.

The `; key=value` form keeps the field readable and lets
`list_reception_passage_analyses(analyst="model=claude-opus-5-5")` pick out a
family of analysts by substring.

**The server trusts the analyst.** The classification changes often —
dimensions and values come and go — so the server neither keeps a copy of it
nor reads the file. It trusts the analyst to have applied the version named in
`classificationVersion` and checks only the form of what arrives: dimension ids
`R.<kebab-case>` / `C.<kebab-case>`, value ids in kebab-case, the failure
markers above. Whether a value exists in that version, and whether a dimension
takes one value or several, is not checked. A new dimension needs no change to
the server: any property of the dimension form (`[rc]` followed by capitalised
parts, `rNewThing`) is accepted on this type, and the property name maps back to
the dimension id, so analyses of every version read back in full.

Once the classification settles, the plan is to give it a strict,
machine-readable schema (YAML) and validate against that.

Analyses are made by hand or by an agent and no import rebuilds them, so the
graph backup exports them, `analyzes` edges included.

## `interpretation`

One reading of a verse or a group of verses: what church writers read into those
words, whoever holds it. All the writers who read the verse alike lead to one
interpretation. A `notion` is the next level up: an idea not bound to a verse,
which `isSupportedBy` (or `isChallengedBy`) the interpretations it rests on.

```
interpretation -refersTo->       verse | verseGroup
interpretation -isSupportedBy->  receptionPassageAnalysis   the author holds it (own or accepted)
interpretation -isChallengedBy-> receptionPassageAnalysis   the author rejects it
interpretation -refersTo->       receptionPassageAnalysis   the author only reports it
interpretation -isSupportedBy->  person                     its one known holder
notion         -isSupportedBy->  interpretation
```

The caption is `<verse caption>: <claim>` and names no holder: who holds it is in
the edges. `description` holds `Claim:` / `Includes:` / `Not:` lines. Those made by
theo-research's `build_interpretations.py` end in ` (AI)`. Until 2026-12-11 they
were notions. Tools: `create_` / `update_` / `get_..._by_caption` /
`delete_..._by_caption` `interpretation` and `list_interpretations`.

## `interpretationBuildRun`

One batch run that puts the meanings of analyses (the lines of their
`referenceExegesis`) into interpretations, normally made by theo-research's
`build_interpretations.py`. Until 2026-12-11 it was `notionBuildRun`.

```
interpretationBuildRun -refersTo-> interpretation
interpretationBuildRun -analyzes-> receptionPassageAnalysis
```

The edges the graph already has: `refersTo` an interpretation the run made or gave
more meanings (how many of each: `interpretationsCreated`, `interpretationsExtended`);
`analyzes` an analysis whose meanings the run put into interpretations. Read from the
other end they are `isReferredBy` and `isAnalyzedBy`. An analysis's own passage stays
the one it `analyzes` itself. Not `contains`: the notion trees read that edge as
group membership. One edge per run, label and target. Deleting a run keeps its
interpretations and analyses. Tools:
`create_` / `get_..._by_caption` / `update_` / `delete_..._by_caption`
`interpretation_build_run` and `list_interpretation_build_runs`.

| Property | Meaning |
|---|---|
| `caption` | given by the caller, else `Interpretation build run <startedAt>`; unique |
| `startedAt`, `finishedAt` | ISO 8601, stored in UTC to the second |
| `runStatus` | `running`, `completed` or `interrupted` |
| `analyst` | what the run was made with, format as in the analyses |
| `selectionCriteria` | free text: which meanings were taken (a verse, a range) |
| `meaningsSelected` | the meanings the criteria gave that were not placed yet |
| `meaningsPlaced`, `meaningsWithdrawn` | placed into interpretations; taken out of them because their passage was analyzed again |
| `interpretationsCreated`, `interpretationsExtended` | of the interpretations it refers to: made by the run, and existing ones given more meanings |
| `personsCreated` | persons the run added as the one known holder of a reported reading |
| `callsMade` | model calls |
| `durationSeconds`, `costUsd`, `tokens…` | of the whole run |
| `comments`, `problems` | free text |

## `receptionPassageAnalysisRun`

One batch run of analyses, normally made by theo-research's `run_analysis.py`.

```
receptionPassageAnalysisRun -contains-> receptionPassageAnalysis
receptionPassageAnalysisRun -failedOn-> receptionPassage
```

`failedOn` says that the run tried the passage and got no analysis that could be
stored. Who tried, and under which classification version, are the run's
`analyst` and `classificationVersion`; the edge carries `failureKind`
(`no-analysis`, `rejected`, `repeated-error`) and `failureReason` (free text),
both required, one edge per run and passage. Read from the passage it is
`failedIn`. It is written with `failedPassages` / `addFailedPassages` of
the run tools, taken back with `delete_relationship`, and
`list_reception_passages(notFailedOnBy=..., notFailedOnUnderVersion=...)` leaves
such passages out. The graph backup keeps the edges with their properties.
`passagesFailed` counts every failure of the run, so it may exceed the number
of its `failedOn` edges.

An analysis belongs to at most one run, and need not belong to any. Deleting a
run keeps its analyses. Tools: `create_` / `get_..._by_caption` / `update_` /
`delete_..._by_caption` `reception_passage_analysis_run` and
`list_reception_passage_analysis_runs`; the analyses of a run come in full from
`list_reception_passage_analyses(runCaption=...)`, and
`create_reception_passage_analysis(runCaption=...)` puts a new one into a run.

| Property | Meaning |
|---|---|
| `caption` | given by the caller, else `Analysis run <startedAt>` |
| `startedAt`, `finishedAt` | ISO 8601, stored in UTC to the second |
| `runStatus` | `running`, `completed` or `interrupted`. Not `status`, which is the quotations' property |
| `analyst`, `classificationVersion` | what the run was made with, formats as in the analyses |
| `selectionCriteria` | free text: how the passages were chosen |
| `passagesSelected` | how many passages the criteria gave. Those neither stored, skipped nor failed were not run |
| `passagesStored`, `passagesSkipped`, `passagesFailed` | outcomes |
| `durationSeconds` | wall clock of the whole run |
| `costUsd`, `tokens*` | of the whole run, **failed sessions included**, so not the sums over its analyses |
| `comments` | remarks made in the course of the run |
| `problems` | what went wrong |

The counts are stored as the runner reports them; `analysisCount` in the tool
responses is counted from the edges, so it follows later deletions.

## Before a bulk import

- The export is **John only**: all 72 466 rows have `start_book = Jn`, across 2401
  works and 437 authors.
- 72 466 passages is twice everything non-verse now in the graph, which is why
  `receptionPassage` is excluded from the backup by default
  (`DEFAULT_EXCLUDED_VERTEX_LABELS`), like `verse`: both are re-imported from
  their own source, and a file of tens of megabytes rewritten in full on every
  run would make the diff useless. Note that the *edges* of excluded vertices are
  are excluded by *shape* rather than by label, through
  `DEFAULT_EXCLUDED_EDGE_TRIPLES_BY_TYPE`: `receptionWork -contains->
  receptionPassage` and `receptionPassage -refersTo-> verse|verseGroup`, around
  145 000 records for a full import, which the import itself re-creates.
  The filter runs inside the traversal, so those rows never cross the wire.

  It is a shape and not a label on purpose. `contains` and `refersTo` also carry
  the notion tree and the hand-made links from notions and quotations to verses —
  1711 such edges today — and "any edge touching an excluded vertex type" would
  silently drop all of them, including `verse -isParallelTo-> verse`, which
  nothing but the backup can reconstruct. A shape is dropped only while the
  vertex type it belongs to is excluded: export the passages and their edges come
  back with them.
- Build the work-to-corpus table first: without `corpusPath` and `ctsUrn` the
  passages cannot be located, however many fields they carry. Match `titleLatin`
  against the folder names under the author's `tlgAuthorId`, then review by hand.
  Importing only the Greek works that exist in the corpus keeps this tractable —
  Latin works are not in the corpus at all, which holds TLG alone.
