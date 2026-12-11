"""Render a Relate query result as a standalone interactive HTML graph (neo4j-viz)."""

from pathlib import Path

from relate.viz import to_visualization_graph

from . import graph as g

CAPTIONS = {"Item": "name", "Issue": "name", "PullRequest": "name", "User": "login",
            "Label": "name", "File": "name", "Module": "path", "Note": "text", "Repo": "name"}


def render_issue(db, number: int, out: Path) -> Path:
    vg = to_visualization_graph(g.neighborhood(db, number), node_caption=CAPTIONS)
    try:
        vg.color_nodes(property="labels")
    except Exception:
        pass
    html = vg.render(initial_zoom=0.9, width="100%", height="760px")
    html = getattr(html, "data", html)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_wrap(html, number))
    return out


def _wrap(inner: str, number: int) -> str:
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<title>IssueGraph · #{number}</title>
<style>body{{font-family:system-ui,sans-serif;margin:0;background:#fafafa}}
header{{padding:14px 20px;background:#0b1f33;color:#fff}} header b{{color:#59d6a4}}</style>
</head><body><header><b>IssueGraph</b> · connected context for issue #{number} ·
stored in a Relate graph</header>{inner}</body></html>"""
