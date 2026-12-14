from __future__ import annotations

# Canonical label mapping (case-insensitive inputs)
LABELS_CANON: dict[str, str] = {
    "notion": "notion",
    "interpretation": "interpretation",
    "person": "person",
    "scholarlywork": "scholarlyWork",
    "scholarlyWork": "scholarlyWork",
    "verse": "verse",
    "quotation": "quotation",
    "notiongroup": "notionGroup",
    "notionGroup": "notionGroup",
    "versegroup": "verseGroup",
    "verseGroup": "verseGroup",
    "receptionwork": "receptionWork",
    "receptionWork": "receptionWork",
    "receptionpassage": "receptionPassage",
    "receptionPassage": "receptionPassage",
    "receptionpassageanalysis": "receptionPassageAnalysis",
    "receptionPassageAnalysis": "receptionPassageAnalysis",
    "receptionpassageanalysisrun": "receptionPassageAnalysisRun",
    "receptionPassageAnalysisRun": "receptionPassageAnalysisRun",
    "interpretationbuildrun": "interpretationBuildRun",
    "interpretationBuildRun": "interpretationBuildRun",
    "notionbuildrun": "notionBuildRun",
    "notionBuildRun": "notionBuildRun",
    "test": "test",
}

# Edge labels allowed by your schema (support both spellings where schema differed)
ALLOWED_EDGE_LABELS: set[str] = {
    "refersTo",
    "contains",
    "isSupportedBy",
    "isChallengedBy",
    "isParallelTo",
    "next",
    "writtenBy",
    "analyzes",
    "failedOn",
    "tests",
}

# A pre-critical work that receives Scripture (patristic, rabbinic, medieval …).
# `corpusPath` is the one field that proves the link to the normalized corpus is
# established; `ctsUrn` is read out of that file, never guessed. `corpusLocator`
# says how the passages' printed-edition coordinates are read in that file: a JSON
# object whose format is theo-research's `docs/corpus-locator.md`; the server only
# checks that it is one. `tlgAuthorId` is
# **temporary** — raw material for the semi-automatic corpus matching, duplicated
# from the author; the source of truth moves to `person` once it carries fields.
RECEPTION_WORK_PROPS: set[str] = {
    "caption",
    "title",
    "titleLatin",
    "abbreviation",
    "language",
    "ctsUrn",
    "tlgAuthorId",
    "corpusPath",
    "corpusLocator",
    "clavis",
    "dateNotBefore",
    "dateNotAfter",
    "fragmentary",
    "source",
    "sourceId",
    "sourceKey",
    "sourceUrl",
    "note",
}

# A passage of a receptionWork that quotes or alludes to Scripture.
# The locus as the source gives it (`edition` + `locus*`/`page*`/`line*`) is kept
# apart from `ctsUrn`, the resolved pointer into the normalized corpus, so that an
# unresolved passage cannot pass for a resolved one — see `ctsUrnStatus`.
RECEPTION_PASSAGE_PROPS: set[str] = {
    "caption",
    # locus as printed in the source's edition
    "edition",
    "editionName",
    "locusStart",
    "locusEnd",
    "locusLevels",
    "pageStart",
    "pageEnd",
    "subpageStart",
    "subpageEnd",
    "lineStart",
    "lineEnd",
    "citation",
    # resolved pointer into the normalized corpus
    "ctsUrn",
    "ctsUrnStatus",
    # the biblical reference as the source states it
    "reference",
    "referenceSystem",
    "referenceType",
    "certainty",
    "verificationStatus",
    "sourceTags",
    # text and translations
    "textOriginal",
    "textLanguage",
    "textNormalized",
    "textEn",
    "textRu",
    "textDe",
    # provenance and notes
    "attributedTo",
    "note",
    "source",
    "sourceId",
    "sourceKey",
}

# An author. `shortName` is the compact form that prefixes the captions of the
# author's receptionPassages (`Cyril of Alexandria`, `Ps.-Athanasius`,
# `Chrysostom (?)`); the biblIndex authors get theirs from
# `scripts/data/biblindex-author-short-names.csv`.
PERSON_PROPS: set[str] = {
    "caption",
    "shortName",
    "nameLatin",
    "abbreviation",
    "source",
    "sourceId",
    "sourceKey",
    "sourceUrl",
}

# The result of classifying one receptionPassage against the classification of
# reception passages (theo-research, `classifications/reception-passages.md`):
# `receptionPassageAnalysis -analyzes-> receptionPassage`. A passage may have
# several analyses — by different analysts, under different versions. Besides
# these fixed fields, an analysis carries one property per classification
# dimension (`R.wording` -> `rWording`). The dimensions are not listed here: the
# classification changes often, so any property of that form is accepted
# (`is_dimension_property` in `reception_classification.py`).
RECEPTION_PASSAGE_ANALYSIS_PROPS: set[str] = {
    "caption",
    "analyst",
    "classificationVersion",
    # the text the analysis was made on: the passage with its Scripture reference,
    # what surrounds it, and a translation of all three into English and, optionally,
    # Russian, in each of which ▶ … ◀ marks off the passage itself
    "textBefore",
    "textPassage",
    "textAfter",
    "translationEn",
    "translationRu",
    # what the analysis cost: tokens spent, by kind (each kind is priced
    # differently; see TOKEN_FIELDS in reception_classification.py), and seconds taken
    "tokensInput",
    "tokensCacheWrite5m",
    "tokensCacheWrite1h",
    "tokensCacheRead",
    "tokensOutput",
    "durationSeconds",
    "costUsd",                 # the price of those tokens in USD, by the client's price list
    # the reading the classification rests on, each a short description
    "referencePurpose",        # what the author refers to Scripture for
    "contextPurpose",          # what the surrounding unit is for
    "contextQuestion",         # the implied question the unit answers
    "contextAnswer",           # the unit's answer to it
    "contextRejectedAnswer",   # the implied alternative answer the unit refutes
    # meanings the passage draws from Scripture beyond the evident, free text; "—" if none
    "referenceExegesis",
    # dimensions whose value fits only with strain (~); a dimension the analyst
    # could not apply carries a failure marker instead (`!no-fit`, ...)
    "strainedDimensions",
    # dimensions carrying a failure marker, kept by the server for querying
    "failedDimensions",
    # individual opponents, which the classification itself does not list
    "opponents",
    # the lines and words each value rests on
    "evidence",
    # the analyst's own remarks, including on dimensions that need rework
    "analystNotes",
    # a person's verdict on the analysis; absent until someone has looked at it
    "reviewStatus",            # one of ANALYSIS_REVIEW_STATUSES; new analyses: unreviewed
    "reviewer",                # who gave the verdict
    "reviewedAt",              # when, in the form of `createdAt`
    "reviewNote",              # why: what is wrong with it, or what was checked
}

# One batch run of passage analyses:
# `receptionPassageAnalysisRun -contains-> receptionPassageAnalysis`. Its cost and
# tokens are those of the whole run, failed sessions included, so they are not the
# sums over the contained analyses.
RECEPTION_PASSAGE_ANALYSIS_RUN_PROPS: set[str] = {
    "caption",
    "startedAt",
    "finishedAt",
    "runStatus",               # not `status`: that key belongs to quotations
    "analyst",
    "classificationVersion",
    "selectionCriteria",       # how the passages of the run were chosen, free text
    "passagesSelected",
    "passagesStored",
    "passagesSkipped",
    "passagesFailed",
    "durationSeconds",         # wall clock of the whole run
    "costUsd",
    "tokensInput",
    "tokensCacheWrite5m",
    "tokensCacheWrite1h",
    "tokensCacheRead",
    "tokensOutput",
    "comments",                # remarks made in the course of the run
    "problems",                # what went wrong
}

# One interpretation of a verse or a group of verses: what church writers read into
# those words, whoever holds it. Made by theo-research's `build_interpretations.py`
# from the meanings of analyses (their `referenceExegesis`), one interpretation for
# all the writers who read the verse alike. Its edges, all of labels the graph has:
# `-refersTo->` the verse or verseGroup it interprets; `-isSupportedBy->` an analysis
# whose author holds it (own or accepted), `-isChallengedBy->` one whose author
# rejects it, `-refersTo->` one whose author only reports it; `-isSupportedBy->` the
# person who holds it, when that is one known person. A notion (an idea not bound to
# a verse) `-isSupportedBy->` / `-isChallengedBy->` the interpretations it rests on.
# `description`: Claim / Includes / Not, what belongs to it and what does not.
INTERPRETATION_PROPS: set[str] = {"caption", "description", "analyst"}

# One batch run that turns the meanings of analyses (their `referenceExegesis`) into
# interpretations, made by theo-research's `build_interpretations.py`, with the edges
# the graph has: `interpretationBuildRun -refersTo-> interpretation` (made by the run,
# or given more meanings by it) and `interpretationBuildRun -analyzes->
# receptionPassageAnalysis` (an analysis whose meanings the run placed). Not
# `contains`: the notion trees read that edge as group membership.
INTERPRETATION_BUILD_RUN_PROPS: set[str] = {
    "caption",
    "startedAt",
    "finishedAt",
    "runStatus",               # one of RUN_STATUSES
    "analyst",                 # as in the analyses
    "selectionCriteria",       # which meanings the run took (a verse, a range), free text
    "meaningsSelected",        # meanings the criteria gave that were not placed yet
    "meaningsPlaced",          # put into an interpretation by the run
    "meaningsWithdrawn",       # taken out of their interpretations: their passage was analyzed again
    "interpretationsCreated",  # of the interpretations it refers to, those the run made
    "interpretationsExtended", # and those that existed and got more meanings
    "personsCreated",          # persons the run added: the one known holder of a reported reading
    "callsMade",               # model calls
    "durationSeconds",         # wall clock of the whole run
    "costUsd",
    "tokensInput",
    "tokensCacheWrite5m",
    "tokensCacheWrite1h",
    "tokensCacheRead",
    "tokensOutput",
    "comments",                # remarks made in the course of the run
    "problems",                # what went wrong
}

# One batch run that builds notions out of interpretations (theo-research's
# `build_notions.py`), kept so that the graph holds the history of the notions.
# Its edges: `notionBuildRun -refersTo-> notion / notionGroup`, the edge carrying
# `role` (what the run did to it), and `notionBuildRun -analyzes-> interpretation`
# (taken by the run, those that rest on no notion too). A notion is the script's to
# change when some run `-refersTo{role: created}->` it; the hand-made ones have no
# such edge. `changes`: what the run did to vertices that no longer exist (merged,
# deleted, renamed), as a JSON object, since no edge can point at them.
NOTION_BUILD_RUN_PROPS: set[str] = {
    "caption",
    "startedAt",
    "finishedAt",
    "runStatus",               # one of RUN_STATUSES
    "analyst",                 # as in the analyses
    "mode",                    # one of NOTION_BUILD_RUN_MODES
    "selectionCriteria",       # which interpretations the run took, free text
    "interpretationsSelected",
    "interpretationsLinked",        # linked to at least one notion
    "interpretationsWithoutNotion", # rest on no idea
    "notionsCreated",
    "notionsLinked",           # existing notions given more interpretations
    "notionsMerged",           # merged into others, and so gone
    "notionsSplit",
    "notionsRewritten",
    "notionsDeleted",
    "groupsCreated",
    "groupsDeleted",
    "referencesAdded",
    "referencesRemoved",
    "callsMade",
    "durationSeconds",
    "costUsd",
    "tokensInput",
    "tokensCacheWrite5m",
    "tokensCacheWrite1h",
    "tokensCacheRead",
    "tokensOutput",
    "comments",
    "problems",
    "changes",
}
NOTION_BUILD_RUN_MODES: tuple[str, ...] = ("initial", "incremental", "revision")

# `role` of a `notionBuildRun -refersTo->` edge, by the type it points at.
NOTION_BUILD_RUN_ROLES: dict[str, tuple[str, ...]] = {
    "notion": ("created", "linked", "rewritten", "mergedInto", "split", "moved", "referenced"),
    # referenced: the run added or withdrew a `notionGroup -refersTo->` edge to the notion
    "notionGroup": ("created", "rewritten"),
}

# `receptionPassageAnalysisRun -failedOn-> receptionPassage`: the run tried the
# passage and got no analysis that could be stored. The run says by whom and under
# which classification version; the edge carries these two properties.
FAILURE_KINDS: tuple[str, ...] = ("no-analysis", "rejected", "repeated-error")
FAILURE_PROPS: tuple[str, ...] = ("failureKind", "failureReason")

# Values of an analysis's `reviewStatus`. `unreviewed` is the default; the other two are a
# person's verdict, which comes with `reviewer` and `reviewedAt`.
ANALYSIS_REVIEW_STATUSES: tuple[str, ...] = ("unreviewed", "accepted", "rejected")
ANALYSIS_REVIEW_DEFAULT = "unreviewed"
ANALYSIS_REVIEW_FIELDS: tuple[str, ...] = ("reviewer", "reviewedAt", "reviewNote")

# The result of testing one vertex: `test -tests-> <any vertex>` (theo-research, `docs/tests.md`).
# The edge is made by `create_test` alone and never changed: it drops with its target, and the
# test, orphaned, keeps `targetType`, `targetCaption` and the snapshot. A test is a record of what
# happened, like a run: not correctable, never updated. The server writes `createdAt`, the
# snapshot of the target and its hash, and derives the field lists and `testStatus` from
# `results`; the caller gives the rest.
TEST_PROPS: set[str] = {
    "caption",          # `<targetCaption> · <testKind> @ <createdAt>`
    "createdAt",        # ISO 8601 UTC, set by the server
    "tester",           # actor: user:<login>, script:<script>@<run caption>, claude:<model>
    "testKind",         # which test case: a free name, one line
    "method",           # how it was tested (skill, commit, model, effort), free text
    "note",             # the tester's general remark
    "targetType",       # the target's type and caption at the time of the test
    "targetCaption",
    "snapshot",         # JSON: the target's properties and edges at the time of the test
    "snapshotHash",     # sha256 of the target's content (service fields and edges left out)
    "results",          # JSON: [{field, verdict, reason}], verdict one of TEST_VERDICTS
    "testedFields",     # ", "-joined, derived from results, in their order
    "passedFields",
    "failedFields",
    "doubtfulFields",
    "testStatus",       # one of TEST_VERDICTS: failed if any failed, else doubtful if any, else passed
}
TEST_VERDICTS: tuple[str, ...] = ("passed", "failed", "doubtful")

# Values of `runStatus`.
RUN_STATUSES: tuple[str, ...] = ("running", "completed", "interrupted")

ALLOWED_PROPS: dict[str, set[str]] = {
    "notion": {"caption", "description", "quotation", "analyst"},
    "interpretation": INTERPRETATION_PROPS,
    "person": PERSON_PROPS,
    "scholarlyWork": {"caption"},
    "verse": {"chapter", "RST", "bookShort", "book", "caption", "importIndex", "verse"},
    "quotation": {"caption", "text", "book", "position", "status", "importIndex"},
    "notionGroup": {"caption", "description"},
    "verseGroup": {"caption"},
    "receptionWork": RECEPTION_WORK_PROPS,
    "receptionPassage": RECEPTION_PASSAGE_PROPS,
    "receptionPassageAnalysis": RECEPTION_PASSAGE_ANALYSIS_PROPS,
    "receptionPassageAnalysisRun": RECEPTION_PASSAGE_ANALYSIS_RUN_PROPS,
    "interpretationBuildRun": INTERPRETATION_BUILD_RUN_PROPS,
    "notionBuildRun": NOTION_BUILD_RUN_PROPS,
    "test": TEST_PROPS,
}

REQUIRED_PROPS: dict[str, set[str]] = {
    "notion": {"caption"},
    "interpretation": {"caption"},
    "person": {"caption"},
    "scholarlyWork": {"caption"},
    "verse": {"caption"},
    "quotation": {"caption", "text", "book", "position", "importIndex"},
    "notionGroup": {"caption"},
    "verseGroup": {"caption"},
    "receptionWork": {"caption"},
    "receptionPassage": {"caption"},
    "receptionPassageAnalysis": {"caption", "analyst", "classificationVersion"},
    "receptionPassageAnalysisRun": {"caption", "startedAt"},
    "interpretationBuildRun": {"caption", "startedAt"},
    "notionBuildRun": {"caption", "startedAt"},
    "test": {"caption", "tester", "testKind", "targetType", "targetCaption", "snapshot",
             "snapshotHash", "results", "testedFields", "testStatus"},
}

# The logical levels of a biblIndex locus, in the order `locusStart` joins them.
# `locusLevels` names the ones a passage's locus holds, e.g. `book.paragraph`.
LOCUS_LEVELS: tuple[str, ...] = ("book", "chapter", "paragraph")

# Values accepted by the controlled-vocabulary properties of receptionPassage.
# `sourceTags` keeps the source's own vocabulary verbatim instead.
RECEPTION_PASSAGE_ENUMS: dict[str, set[str]] = {
    "ctsUrnStatus": {"exact", "approximate", "unresolved"},
    "referenceType": {"quotation", "allusion", "lemma", "paraphrase"},
    "certainty": {"certain", "uncertain"},
    "verificationStatus": {"checked", "unchecked", "error"},
}

# Correctable vertices (theo-research, `docs/correctable-entities.md`): content that may be found
# wrong and fixed. Each records who made it and when, and a journal of its corrections, a
# correction being a change its caller declares a fix by passing `correction`. These properties are
# the server's to write (corrections.py), never accepted in `properties`.
CORRECTABLE_LABELS: frozenset[str] = frozenset({
    "notion", "notionGroup", "interpretation", "receptionPassage", "receptionPassageAnalysis",
    "receptionWork", "person", "scholarlyWork", "quotation", "verseGroup",
})
CORRECTION_PROPS: tuple[str, ...] = (
    "createdAt",        # ISO 8601 UTC, set when the vertex is created
    "createdBy",        # actor, from the create tool's `createdBy`
    "correctedAt",      # time of the last correction
    "correctedBy",      # actor of the last correction
    "correctionCount",  # number of entries in the journal
    "correctedFields",  # every field ever corrected, ", "-joined, in order of first appearance
    "correctionLog",    # the journal, append-only Markdown
)
# Fields whose changes are service, not content: never listed as corrected.
CORRECTION_SERVICE_FIELDS: dict[str, frozenset[str]] = {
    "quotation": frozenset({"status"}),
    "receptionPassageAnalysis": frozenset({
        "reviewStatus", "reviewer", "reviewedAt", "reviewNote", "failedDimensions",
    }),
}
# Vertex types whose edges to a correctable vertex are service: a run's record of its work, a
# test's of what it tested.
CORRECTION_SERVICE_ENDS: frozenset[str] = frozenset({
    "receptionPassageAnalysisRun", "interpretationBuildRun", "notionBuildRun", "test",
})
