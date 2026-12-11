"""Backtest: would IssueGraph have pointed a newcomer to the right code?

For every issue that a PR in the graph CLOSES, we rebuild the Relate graph
*without that PR* (as if the issue were brand new and unfixed), ask IssueGraph
for its briefing, and compare it with what the real fix touched:

  module@3   one of the top-3 suggested modules contains a file the fix changed
  file@8     one of the top-8 "start reading here" files was changed by the fix
  expert@5   the person who actually wrote the fix is in the top-5 "ask these people"

Baseline: "popularity", the globally most-changed modules, files and authors
in the same graph (what you'd guess from repo activity alone, without the issue's
connections).
"""

import json
import tempfile
from pathlib import Path

from . import graph as g


def _truth(files):
    paths = [f["filename"] for f in files if not f["filename"].startswith(".changeset/")]
    return {g.module_of(p) for p in paths}, set(paths)


def _popularity(db):
    mods = [r["m"] for r in db.execute("""
        MATCH (m:Module)<-[:PART_OF]-(:File)<-[:TOUCHES]-(pr:PullRequest)
        RETURN m.path AS m, count(DISTINCT pr) AS c ORDER BY c DESC LIMIT 3""").fetchall()]
    files = [r["f"] for r in db.execute("""
        MATCH (f:File)<-[:TOUCHES]-(pr:PullRequest)
        RETURN f.path AS f, count(DISTINCT pr) AS c ORDER BY c DESC LIMIT 8""").fetchall()]
    users = [r["u"] for r in db.execute("""
        MATCH (u:User)-[:OPENED]->(pr:PullRequest)-[:TOUCHES]->(:File)
        WHERE NOT u.login ENDS WITH '[bot]'
        RETURN u.login AS u, count(DISTINCT pr) AS c ORDER BY c DESC LIMIT 5""").fetchall()]
    return mods, files, users


def run(repo, items, pr_files, verbose=False):
    by_num = {i["number"]: i for i in items}
    # find (issue, fixing PR) pairs from the full graph
    with tempfile.TemporaryDirectory() as tmp:
        full = str(Path(tmp) / "full.rl")
        g.build(full, repo, items, pr_files)
        db = g.connect(full, read_only=True)
        pairs = db.execute("""
            MATCH (pr:PullRequest)-[:CLOSES]->(i:Issue)
            RETURN pr.number AS pr, i.number AS issue ORDER BY issue""").fetchall()
        db.close()

        cases = []
        for p in pairs:
            files = pr_files.get(str(p["pr"]))
            if not files:
                continue
            truth_mods, truth_files = _truth(files)
            if not truth_files:
                continue
            author = (by_num[p["pr"]].get("user") or {}).get("login", "")
            # rebuild without the fixing PR
            store = str(Path(tmp) / f"bt_{p['issue']}.rl")
            items_wo = [i for i in items if i["number"] != p["pr"]]
            pf_wo = {k: v for k, v in pr_files.items() if k != str(p["pr"])}
            g.build(store, repo, items_wo, pf_wo)
            db = g.connect(store, read_only=True)
            ctx = g.issue_context(db, p["issue"])
            pop_m, pop_f, pop_u = _popularity(db)
            db.close()

            pred_m = [m["module"] for m in ctx["modules"][:3]]
            pred_f = [f["file"] for f in ctx["files"][:8]]
            pred_u = [e["login"] for e in ctx["experts"][:5]]
            case = {
                "issue": p["issue"], "fix_pr": p["pr"], "fix_author": author,
                "title": by_num[p["issue"]]["title"][:80],
                "truth_modules": sorted(truth_mods),
                "issuegraph": {"module": bool(truth_mods & set(pred_m)),
                               "file": bool(truth_files & set(pred_f)),
                               "expert": author in pred_u},
                "popularity": {"module": bool(truth_mods & set(pop_m)),
                               "file": bool(truth_files & set(pop_f)),
                               "expert": author in pop_u},
                "predicted_modules": pred_m,
                "human_fix": not author.endswith("[bot]"),
            }
            cases.append(case)
            if verbose:
                print(f"#{p['issue']:<6} fix #{p['pr']}  graph={case['issuegraph']}  pop={case['popularity']}")

    def rate(method, key, subset):
        sub = [c for c in cases if subset(c)]
        hits = sum(c[method][key] for c in sub)
        return {"hits": hits, "n": len(sub), "rate": round(hits / len(sub), 3) if sub else None}

    summary = {}
    for method in ("issuegraph", "popularity"):
        summary[method] = {
            "module@3": rate(method, "module", lambda c: True),
            "file@8": rate(method, "file", lambda c: True),
            "expert@5": rate(method, "expert", lambda c: c["human_fix"]),
        }
    return {"repo": repo, "cases": len(cases), "summary": summary, "details": cases}


def print_report(res):
    print(f"\nBacktest on {res['repo']}: {res['cases']} issues whose fixing PR was hidden\n")
    print(f"{'metric':<10} {'IssueGraph':>16} {'Popularity':>16}")
    for k in ("module@3", "file@8", "expert@5"):
        a, b = res["summary"]["issuegraph"][k], res["summary"]["popularity"][k]
        fmt = lambda r: f"{r['hits']}/{r['n']} ({(r['rate'] or 0)*100:.0f}%)"
        print(f"{k:<10} {fmt(a):>16} {fmt(b):>16}")
    print("\n(expert@5 counts only human-written fixes)\n")


def save(res, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(res, indent=1))
