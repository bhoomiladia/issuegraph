"""IssueGraph CLI.

  python -m issuegraph ingest medusajs/medusa            # fetch from GitHub + build store
  python -m issuegraph build  medusajs/medusa            # rebuild store from cached JSON (offline)
  python -m issuegraph stats
  python -m issuegraph context 16978                     # contributor briefing for an issue
  python -m issuegraph experts packages/modules/cart     # who knows this code
  python -m issuegraph starters                          # open issues with the most context
  python -m issuegraph note 16978 "repro needs a region"  # write memory back to the graph
  python -m issuegraph viz 16978                         # interactive HTML graph
  python -m issuegraph cypher "MATCH (m:Module) RETURN m.path LIMIT 5"
  python -m issuegraph backtest medusajs/medusa          # hide each fix PR, check predictions
  python -m issuegraph export                            # docs/graph.json for the browser explorer
"""

import argparse
import json
import os
from pathlib import Path

from . import graph as g

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE = os.environ.get("ISSUEGRAPH_STORE", str(ROOT / "store" / "issuegraph.rl"))
DATA = ROOT / "data"


def print_context(ctx):
    if not ctx:
        print("Issue not in graph.")
        return
    print(f"\n#{ctx['number']}  {ctx['title']}  [{ctx['state']}]  by @{ctx['author']}")
    print(f"labels: {', '.join(ctx['labels']) or '-'}\n{ctx['url']}\n")
    sections = [
        ("Linked PRs / issues", ctx["linked"], lambda r: f"{r['kind']} #{r['number']} ({r['via']}, {r['state']}) {r['title']}"),
        ("Modules involved", ctx["modules"], lambda r: f"{r['module']}  ({r['recent_prs']} recent PRs)\n      why: {r['why']}"),
        ("Start reading here", ctx["files"], lambda r: f"{r['file']}  ({r['prs']} PRs, churn {r['churn']})\n      why: {r['why']}"),
        ("Ask these people", ctx["experts"], lambda r: f"@{r['login']}  ({r['prs']} PRs)\n      why: {r['why']}"),
        ("Similar issues", ctx["similar"], lambda r: f"#{r['number']} [{r['state']}] {r['title']}  (via {', '.join(map(str, r['via']))})"),
        ("Notes from earlier sessions", ctx["notes"], lambda r: f"{r['at']} {r['author']}: {r['text']}"),
    ]
    for title, rows, fmt in sections:
        print(f"── {title}")
        for r in rows or []:
            print("   " + fmt(r))
        if not rows:
            print("   (none found)")
    print()


def main():
    ap = argparse.ArgumentParser(prog="issuegraph", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default=DEFAULT_STORE, help="Relate single-file store (.rl)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest"); p.add_argument("repo"); p.add_argument("--pages", type=int, default=2)
    p.add_argument("--pr-files", type=int, default=40); p.add_argument("--issue", type=int, action="append", default=[])
    p = sub.add_parser("build"); p.add_argument("repo")
    sub.add_parser("stats")
    p = sub.add_parser("context"); p.add_argument("number", type=int); p.add_argument("--json", action="store_true")
    p = sub.add_parser("experts"); p.add_argument("path")
    sub.add_parser("starters")
    p = sub.add_parser("note"); p.add_argument("number", type=int); p.add_argument("text"); p.add_argument("--author", default="cli")
    p = sub.add_parser("viz"); p.add_argument("number", type=int); p.add_argument("--out")
    p = sub.add_parser("cypher"); p.add_argument("query")
    p = sub.add_parser("backtest"); p.add_argument("repo")
    sub.add_parser("export")
    a = ap.parse_args()

    if a.cmd in ("ingest", "build"):
        from . import github
        if a.cmd == "ingest":
            print(f"Fetching {a.repo} from GitHub…")
            items, files = github.fetch(a.repo, DATA, a.pages, a.pr_files, a.issue)
        else:
            items, files = github.load(a.repo, DATA)
        Path(a.store).parent.mkdir(parents=True, exist_ok=True)
        print(json.dumps(g.build(a.store, a.repo, items, files), indent=1))
        print(f"Relate store written to {a.store}")
        return

    if a.cmd == "backtest":
        from . import github, backtest
        items, files = github.load(a.repo, DATA)
        res = backtest.run(a.repo, items, files, verbose=True)
        backtest.print_report(res)
        backtest.save(res, ROOT / "docs" / "backtest.json")
        return

    read_only = a.cmd not in ("note",)
    db = g.connect(a.store, read_only=read_only)
    if a.cmd == "stats":
        print(json.dumps(g.stats(db), indent=1))
    elif a.cmd == "context":
        ctx = g.issue_context(db, a.number)
        print(json.dumps(ctx, indent=1, default=str) if a.json else "", end="")
        if not a.json:
            print_context(ctx)
    elif a.cmd == "experts":
        for r in g.experts_for_path(db, a.path):
            print(f"@{r['login']:<24} {r['prs']} PRs   e.g. {r['sample_files'][0]}")
    elif a.cmd == "starters":
        for r in g.good_first_issues(db):
            print(f"#{r['number']:<6} {r['related_prs']:>3} related PRs  {r['modules']} modules  {r['title'][:70]}")
    elif a.cmd == "note":
        print("saved" if g.add_note(db, a.number, a.text, a.author) else "issue not found")
    elif a.cmd == "viz":
        from . import viz
        out = Path(a.out or ROOT / "docs" / f"issue-{a.number}.html")
        print(f"wrote {viz.render_issue(db, a.number, out)}")
    elif a.cmd == "export":
        out = ROOT / "docs" / "graph.json"
        data = g.export_json(db)
        out.write_text(json.dumps(data, separators=(",", ":"), default=str))
        print(f"wrote {out} ({len(data['nodes'])} nodes, {len(data['rels'])} relationships)")
    elif a.cmd == "cypher":
        for r in g.read_cypher(db, a.query):
            print(r)
    db.close()


if __name__ == "__main__":
    main()
