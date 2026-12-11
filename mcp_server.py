"""IssueGraph MCP server: gives any MCP agent (Claude Desktop, Claude Code, Cursor…)
connected context about a repository, backed by an embedded Relate graph.

Run:  python mcp_server.py            (stdio transport)
Store: $ISSUEGRAPH_STORE or ./store/issuegraph.rl
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

try:  # mcp >= 2.0
    from mcp.server.mcpserver import MCPServer as FastMCP  # noqa: E402
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP  # noqa: E402

from issuegraph import graph as g  # noqa: E402

STORE = os.environ.get("ISSUEGRAPH_STORE", str(ROOT / "store" / "issuegraph.rl"))
mcp = FastMCP("issuegraph")


def _db(write=False):
    return g.connect(STORE, read_only=not write)


@mcp.tool()
def issue_context(number: int) -> dict:
    """Contributor briefing for an issue or PR: linked PRs, modules involved, the files
    to read first, people who recently changed that code, similar issues, and notes
    left by earlier agent sessions. Call this before working on any issue."""
    db = _db()
    try:
        return g.issue_context(db, number) or {"error": f"#{number} not in graph"}
    finally:
        db.close()


@mcp.tool()
def experts_for_path(path_fragment: str) -> list:
    """People whose recent PRs touched files whose path contains `path_fragment`."""
    db = _db()
    try:
        return g.experts_for_path(db, path_fragment)
    finally:
        db.close()


@mcp.tool()
def starter_issues() -> list:
    """Open issues ranked by how much connected context the graph has for them —
    good picks for a first contribution."""
    db = _db()
    try:
        return g.good_first_issues(db)
    finally:
        db.close()


@mcp.tool()
def remember(number: int, note: str) -> str:
    """Save something you learned about an issue (a repro step, the root-cause file, a
    dead end) as a Note node linked to it, so the next session starts from it."""
    db = _db(write=True)
    try:
        return "saved" if g.add_note(db, number, note, author="mcp-agent") else "issue not found"
    finally:
        db.close()


@mcp.tool()
def graph_schema() -> str:
    """Describe node labels and relationship types, for writing your own Cypher."""
    return g.__doc__


@mcp.tool()
def cypher(query: str) -> list:
    """Run a read-only Cypher query against the IssueGraph Relate store (max 50 rows)."""
    db = _db()
    try:
        return [{k: str(v) if not isinstance(v, (int, float, str, list, type(None))) else v
                 for k, v in r.items()} for r in g.read_cypher(db, query)]
    finally:
        db.close()


if __name__ == "__main__":
    mcp.run()
