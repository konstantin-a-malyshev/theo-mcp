"""Remove `analyzedAt` from the analyses: `createdAt` says the same (theo-research,
`docs/correctable-entities.md`).

Before it goes, `createdAt` takes its value wherever the two differ or `createdAt` is missing, so
the time in the caption stays the vertex's `createdAt`.

Dry run by default; `--apply` writes. It can be repeated.
"""

from __future__ import annotations

import argparse
import asyncio

from gremlin_python.process.graph_traversal import __
from gremlin_python.process.traversal import T

from theo_mcp_server.gremlin_client import get_g_for_tests

BATCH = 100


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="write (default: dry run)")
    args = parser.parse_args()

    g = await get_g_for_tests()
    rows = (g.V().has("type", "receptionPassageAnalysis").has("analyzedAt")
            .project("id", "caption", "analyzedAt", "createdAt")
            .by(T.id).by(__.values("caption")).by(__.values("analyzedAt"))
            .by(__.coalesce(__.values("createdAt"), __.constant("")))
            .toList())
    differ = [r for r in rows if r["createdAt"] != r["analyzedAt"]]
    print(f"analyses with analyzedAt: {len(rows)}; createdAt differs or is missing: {len(differ)}")
    for r in differ[:10]:
        print(f"  {r['caption']}: createdAt {r['createdAt'] or '—'}")
    if not args.apply:
        print("dry run; --apply writes")
        return
    for r in differ:
        t = g.V(r["id"]).property("createdAt", r["analyzedAt"])
        if not r["createdAt"]:  # stored by a server that did not set the created fields yet
            t = t.property("correctionCount", 0)
        t.iterate()
    ids = [r["id"] for r in rows]
    for k in range(0, len(ids), BATCH):
        g.V(*ids[k:k + BATCH]).properties("analyzedAt").drop().iterate()
    print(f"removed from {len(ids)}")


if __name__ == "__main__":
    asyncio.run(main())
