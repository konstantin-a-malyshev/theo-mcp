"""Give the correctable vertices that existed before the journal their `createdBy`, `createdAt`
and `correctionCount = 0` (theo-research, `docs/correctable-entities.md`, rule 8).

Who created a vertex is read from the graph, never guessed:
- a notion or notion group: the notionBuildRun that `-refersTo{role: created}->` it;
- an interpretation: the first interpretationBuildRun that `-refersTo->` it;
- an analysis: the run that `-contains->` it, else its own `analyst`; `createdAt` is `analyzedAt`;
- a vertex whose `source` is "biblindex": import_biblindex.py (no time is known);
- anything else: "unknown", no `createdAt`.
A run gives its `startedAt` as `createdAt`: the vertex was made during the run.

Only vertices without `correctionCount` are touched, so it can be repeated. Writes go in small
batches: a heavy traversal that hits the server's timeout breaks the whole graph.

Dry run by default; `--apply` writes.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter, defaultdict
from typing import Any

from gremlin_python.process.graph_traversal import GraphTraversalSource, __
from gremlin_python.process.traversal import T

from theo_mcp_server.corrections import check_actor
from theo_mcp_server.gremlin_client import get_g_for_tests
from theo_mcp_server.schema import CORRECTABLE_LABELS

BATCH = 200
UNKNOWN = "unknown"


def value(key: str) -> Any:
    return __.coalesce(__.values(key), __.constant(""))


def run_creators(g: GraphTraversalSource, run_type: str, script: str, edge: str,
                 role: str | None = None) -> dict[Any, tuple[str, str]]:
    """Vertex id -> (createdBy, createdAt) of the earliest run of `run_type` that made it."""
    t = g.V().has("type", run_type).as_("run").outE(edge)
    if role:
        t = t.has("role", role)
    rows = (t.inV().id_().as_("made")
            .select("run", "made").by(__.project("caption", "startedAt")
                                      .by(value("caption")).by(value("startedAt"))).by()
            .toList())
    out: dict[Any, tuple[str, str]] = {}
    for row in sorted(rows, key=lambda r: r["run"]["startedAt"]):
        run = row["run"]
        out.setdefault(row["made"], (check_actor(f"script:{script}@{run['caption']}"), run["startedAt"]))
    return out


def actor_of_analyst(analyst: str) -> str:
    """`human:<name>` -> user:<name>; `ai:<agent>; model=<id>…` -> claude:<id>."""
    if analyst.startswith("human:"):
        return check_actor("user:" + analyst.removeprefix("human:"))
    for part in analyst.split(";"):
        key, _, model = part.strip().partition("=")
        if key == "model" and model.startswith("claude"):
            return check_actor("claude:" + model)
    return UNKNOWN


def plan(g: GraphTraversalSource) -> dict[str, dict[tuple[str, str], list[Any]]]:
    """type -> (createdBy, createdAt or "") -> ids of the vertices that get them."""
    creators = {
        **run_creators(g, "notionBuildRun", "build_notions.py", "refersTo", "created"),
        **run_creators(g, "interpretationBuildRun", "build_interpretations.py", "refersTo"),
        **run_creators(g, "receptionPassageAnalysisRun", "run_analysis.py", "contains"),
    }
    out: dict[str, dict[tuple[str, str], list[Any]]] = {}
    for label in sorted(CORRECTABLE_LABELS):
        rows = (g.V().has("type", label).hasNot("correctionCount")
                .project("id", "source", "analyst", "analyzedAt")
                .by(T.id).by(value("source")).by(value("analyst")).by(value("analyzedAt"))
                .toList())
        groups: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for row in rows:
            by, at = creators.get(row["id"], (UNKNOWN, ""))
            if label == "receptionPassageAnalysis":
                if by == UNKNOWN:
                    by = actor_of_analyst(row["analyst"])
                at = row["analyzedAt"]
            elif by == UNKNOWN and row["source"] == "biblindex":
                by = "script:import_biblindex.py"
            groups[(by, at)].append(row["id"])
        out[label] = groups
    return out


def apply(g: GraphTraversalSource, planned: dict[str, dict[tuple[str, str], list[Any]]]) -> int:
    done = 0
    for label, groups in planned.items():
        for (by, at), ids in groups.items():
            for k in range(0, len(ids), BATCH):
                batch = ids[k:k + BATCH]
                t = g.V(*batch).property("createdBy", by).property("correctionCount", 0)
                if at:
                    t = t.property("createdAt", at)
                t.iterate()
                done += len(batch)
                if done // 5000 != (done - len(batch)) // 5000:
                    print(f"  written {done}", flush=True)
        print(f"{label}: done", flush=True)
    return done


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="write (default: dry run)")
    args = parser.parse_args()

    g = await get_g_for_tests()
    planned = plan(g)
    for label, groups in planned.items():
        kinds: Counter[str] = Counter()
        timed = 0
        for (by, at), ids in groups.items():
            kinds[by.split("@")[0] if by.startswith("script:") else by] += len(ids)
            timed += len(ids) if at else 0
        print(f"{label}: {sum(kinds.values())} (with createdAt {timed}) {dict(kinds)}", flush=True)
    if args.apply:
        print(f"written: {apply(g, planned)}")
    else:
        print("dry run; --apply writes")


if __name__ == "__main__":
    asyncio.run(main())
