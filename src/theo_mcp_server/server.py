from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from .gremlin_client import app_lifespan
from .tools.backup import register_backup_tools
from .tools.diagram import register_diagram_tools
from .tools.graph import register_graph_tools


INSTRUCTIONS = """\
theo-mcp is access to the data of the Theo graph and nothing more: it reads, creates, changes, links
and deletes what it is told to, and checks that the data fits the schema. It makes no decisions of
its own. When one change should lead to another (a changed interpretation, edges to withdraw, a
vertex to rebuild), the caller who makes the change decides and does it with these same tools.
Everything a process needs to continue is kept in the graph itself, not in the caller's files."""


def create_mcp() -> FastMCP:
    mcp = FastMCP("theo-mcp", instructions=INSTRUCTIONS, lifespan=app_lifespan, json_response=True)

    # Register tools in a predictable order
    register_graph_tools(mcp)
    register_diagram_tools(mcp)
    register_backup_tools(mcp)

    return mcp


app = create_mcp()
