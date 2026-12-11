"""Build the IssueGraph in Relate and query it for contributor context.

Graph model
-----------
(:Repo {name})
(:Item:Issue {number, title, state, url, created_at, body})      -[:IN_REPO]->(:Repo)
(:Item:PullRequest {number, title, state, merged, url, ...})     -[:IN_REPO]->(:Repo)
(:User {login})            -[:OPENED]->        (:Item)
(:Item)                    -[:LABELED]->       (:Label {name})
(:PullRequest)             -[:TOUCHES {additions, deletions}]-> (:File {path, name})
(:File)                    -[:PART_OF]->       (:Module {path, name})
(:PullRequest)             -[:CLOSES]->        (:Item)     "fixes #123"
(:Item)                    -[:REFERENCES]->    (:Item)     "#123" / issue URLs
(:Issue)                   -[:MENTIONS]->      (:Module)   module name appears in issue text
(:Note {text, author, at}) -[:ABOUT]->         (:Item|:Module|:File)   agent memory
"""

import re
from datetime import datetime, timezone
from pathlib import Path

import relate

STOP = {
    "src", "lib", "utils", "types", "core", "medusa", "test", "tests",
    "packages", "modules", "apps", "www", "docs", "framework", "index",
    "common", "shared", "js", "ts", "dist", "build", "api", "app", "fix",
    "integration", "plugins", "providers", "content", "utils", "loaders",
}
GENERIC_LABELS = ["type: bug", "bug", "requires-team", "good first issue", "help wanted",
                  "enhancement", "type: feature", "feature"]
CLOSE_RE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)", re.I)
HASH_RE = re.compile(r"(?<![\w/])#(\d{2,6})\b")


def connect(store: str, read_only: bool = False):
    return relate.connect(store, read_only=read_only)


def module_of(path: str) -> str:
    """Group a file into a module: packages/modules/product/src/x.ts -> packages/modules/product."""
    parts = path.split("/")
    dirs = parts[:-1]
    if len(dirs) >= 3:
        return "/".join(dirs[:3])
    return "/".join(dirs) if dirs else "(root)"


def _module_keywords(module_path: str):
    name = module_path.rsplit("/", 1)[-1].lower()
    kws = set()
    if len(name) >= 4 and name not in STOP:
        kws.add(name)
        if "-" in name:
            # "medusa-react" -> also "react" is too generic; keep the full name only
            pass
    return kws


def build(store: str, repo: str, items, pr_files, fresh: bool = True):
    """Load cached GitHub data into a Relate single-file (.rl) store."""
    import shutil
    if fresh and Path(store).exists():
        shutil.rmtree(store) if Path(store).is_dir() else Path(store).unlink()
    db = connect(store)
    db.execute("MERGE (r:Repo {name: $repo})", {"repo": repo})

    issues, prs = [], []
    for it in items:
        row = {
            "number": it["number"],
            "title": it["title"],
            "state": it["state"],
            "url": it["html_url"],
            "created_at": it["created_at"],
            "body": (it.get("body") or "")[:4000],
            "comments": it.get("comments", 0),
            "user": (it.get("user") or {}).get("login", "ghost"),
            "labels": [l["name"] for l in it.get("labels", [])],
            "name": f"#{it['number']} {it['title'][:40]}",
        }
        if "pull_request" in it:
            row["merged"] = bool((it["pull_request"] or {}).get("merged_at"))
            prs.append(row)
        else:
            issues.append(row)

    for label, rows in (("Issue", issues), ("PullRequest", prs)):
        extra = ", n.merged = r.merged" if label == "PullRequest" else ""
        db.execute(
            f"""
            UNWIND $rows AS r
            MATCH (repo:Repo {{name: $repo}})
            MERGE (n:Item:{label} {{number: r.number}})
            SET n.title = r.title, n.name = r.name, n.state = r.state, n.url = r.url,
                n.created_at = r.created_at, n.body = r.body,
                n.comments = r.comments{extra}
            MERGE (n)-[:IN_REPO]->(repo)
            MERGE (u:User {{login: r.user}})
            MERGE (u)-[:OPENED]->(n)
            """,
            {"rows": rows, "repo": repo},
        )
        lab_rows = [{"number": r["number"], "label": l} for r in rows for l in r["labels"]]
        db.execute(
            f"""
            UNWIND $rows AS r
            MATCH (n:{label} {{number: r.number}})
            MERGE (l:Label {{name: r.label}})
            MERGE (n)-[:LABELED]->(l)
            """,
            {"rows": lab_rows},
        )

    # Files and modules touched by PRs
    touch_rows = []
    for num, files in pr_files.items():
        for f in files:
            p = f["filename"]
            if p.startswith(".changeset/"):
                continue  # release-note files touch every PR; pure noise
            touch_rows.append({
                "number": int(num), "path": p, "name": p.rsplit("/", 1)[-1],
                "module": module_of(p), "mname": module_of(p).rsplit("/", 1)[-1],
                "add": f["additions"], "del": f["deletions"],
            })
    db.execute(
        """
        UNWIND $rows AS r
        MATCH (pr:PullRequest {number: r.number})
        MERGE (f:File {path: r.path}) SET f.name = r.name
        MERGE (m:Module {path: r.module}) SET m.name = r.mname
        MERGE (f)-[:PART_OF]->(m)
        MERGE (pr)-[t:TOUCHES]->(f) SET t.additions = r.add, t.deletions = r.del
        """,
        {"rows": touch_rows},
    )

    # Cross references parsed from titles/bodies
    numbers = {r["number"] for r in issues + prs}
    closes, refs = [], []
    for r in issues + prs:
        text = f"{r['title']}\n{r['body']}"
        closed = {int(n) for n in CLOSE_RE.findall(text)} if r in prs else set()
        url_refs = {int(n) for n in re.findall(
            rf"github\.com/{re.escape(repo)}/(?:issues|pull)/(\d+)", text)}
        mentioned = {int(n) for n in HASH_RE.findall(text)} | url_refs
        for n in closed & numbers:
            if n != r["number"]:
                closes.append({"src": r["number"], "dst": n})
        for n in (mentioned - closed) & numbers:
            if n != r["number"]:
                refs.append({"src": r["number"], "dst": n})
    db.execute(
        """UNWIND $rows AS r
        MATCH (a:PullRequest {number: r.src}), (b:Item {number: r.dst})
        MERGE (a)-[:CLOSES]->(b)""", {"rows": closes})
    db.execute(
        """UNWIND $rows AS r
        MATCH (a:Item {number: r.src}), (b:Item {number: r.dst})
        MERGE (a)-[:REFERENCES]->(b)""", {"rows": refs})

    # Issue -> Module mentions (keyword match on module names)
    modules = [row["m.path"] for row in
               db.execute("MATCH (m:Module) RETURN m.path").fetchall()]
    kw_to_mod = {}
    for m in modules:
        for kw in _module_keywords(m):
            kw_to_mod.setdefault(kw, set()).add(m)
    mention_rows = []
    for r in issues:
        text = f"{r['title']} {r['body']}".lower()
        for kw, mods in kw_to_mod.items():
            if re.search(rf"(?<![\w-]){re.escape(kw)}(?![\w-])", text):
                for m in mods:
                    mention_rows.append({"number": r["number"], "module": m, "kw": kw})
    db.execute(
        """UNWIND $rows AS r
        MATCH (i:Issue {number: r.number}), (m:Module {path: r.module})
        MERGE (i)-[x:MENTIONS]->(m) SET x.keyword = r.kw""",
        {"rows": mention_rows},
    )
    db.commit()
    s = stats(db)
    db.close()
    return s


def stats(db):
    out = {}
    for label in ("Issue", "PullRequest", "User", "Label", "File", "Module", "Note"):
        out[label] = db.execute(f"MATCH (n:{label}) RETURN count(n) AS c").fetchone()["c"]
    for rel in ("OPENED", "LABELED", "TOUCHES", "PART_OF", "CLOSES", "REFERENCES", "MENTIONS", "ABOUT"):
        out[rel] = db.execute(f"MATCH ()-[r:{rel}]->() RETURN count(r) AS c").fetchone()["c"]
    return out


# ---------------------------------------------------------------- queries

def _rows(db, q, params=None):
    return db.execute(q, params or {}).fetchall()


def issue_context(db, number: int, limit: int = 8):
    """Everything a new contributor needs before touching issue #number."""
    item = _rows(db, """
        MATCH (i:Item {number: $n})
        OPTIONAL MATCH (u:User)-[:OPENED]->(i)
        OPTIONAL MATCH (i)-[:LABELED]->(l:Label)
        RETURN i.number AS number, i.title AS title, i.state AS state, i.url AS url,
               u.login AS author, collect(DISTINCT l.name) AS labels
        """, {"n": number})
    if not item:
        return None
    ctx = dict(item[0])

    # 1. Direct links: PRs that close/reference it, and items it references
    ctx["linked"] = _rows(db, """
        MATCH (i:Item {number: $n})-[r:CLOSES|REFERENCES]-(o:Item)
        RETURN DISTINCT o.number AS number, o.title AS title, type(r) AS via,
               CASE WHEN o:PullRequest THEN 'PR' ELSE 'Issue' END AS kind, o.state AS state
        ORDER BY number DESC LIMIT $k""", {"n": number, "k": limit})

    # 2. Modules: the ones the issue mentions, plus ones touched by linked PRs
    mentioned = _rows(db, """
        MATCH (i:Item {number: $n})-[x:MENTIONS]->(m:Module)
        OPTIONAL MATCH (m)<-[:PART_OF]-(:File)<-[:TOUCHES]-(pr:PullRequest)
        RETURN m.path AS module, count(DISTINCT pr) AS recent_prs,
               'issue text mentions "' + x.keyword + '"' AS why""", {"n": number})
    via_pr = _rows(db, """
        MATCH (i:Item {number: $n})-[:CLOSES|REFERENCES]-(lp:PullRequest)-[:TOUCHES]->(:File)-[:PART_OF]->(m:Module)
        OPTIONAL MATCH (m)<-[:PART_OF]-(:File)<-[:TOUCHES]-(pr:PullRequest)
        RETURN m.path AS module, count(DISTINCT pr) AS recent_prs,
               'linked PR #' + toString(min(lp.number)) + ' changed it' AS why""", {"n": number})
    seen, mods_rows = set(), []
    for r in sorted(via_pr, key=lambda r: -r["recent_prs"]) + sorted(mentioned, key=lambda r: -r["recent_prs"]):
        if r["module"] not in seen:
            seen.add(r["module"]); mods_rows.append(r)
    if len(mods_rows) < 3:  # sparse issue: fall back to repo-wide activity, labelled as such
        for r in _rows(db, """
            MATCH (m:Module)<-[:PART_OF]-(:File)<-[:TOUCHES]-(pr:PullRequest)
            RETURN m.path AS module, count(DISTINCT pr) AS recent_prs,
                   'fallback: most active module in the repo' AS why
            ORDER BY recent_prs DESC LIMIT 3"""):
            if len(mods_rows) >= 3:
                break
            if r["module"] not in seen:
                seen.add(r["module"]); mods_rows.append(r)
    ctx["modules"] = mods_rows[:limit]

    connected = [m["module"] for m in ctx["modules"] if not m["why"].startswith("fallback")]
    mods = connected or [m["module"] for m in ctx["modules"]]

    # 3. Where to start reading: hottest files in those modules
    ctx["files"] = _rows(db, """
        MATCH (m:Module)<-[:PART_OF]-(f:File)<-[t:TOUCHES]-(pr:PullRequest)
        WHERE m.path IN $mods
        WITH f, m, count(DISTINCT pr) AS prs, sum(t.additions + t.deletions) AS churn,
             collect(DISTINCT pr.number) AS pr_numbers
        RETURN f.path AS file, prs, churn,
               'in ' + m.name + ', changed by PR #' + toString(pr_numbers[0]) +
               CASE WHEN prs > 1 THEN ' and ' + toString(prs - 1) + ' more' ELSE '' END AS why
        ORDER BY prs DESC, churn DESC LIMIT $k""", {"mods": mods, "k": limit})

    # 4. Who to ask: people whose PRs touched those modules (4 hops)
    ctx["experts"] = _rows(db, """
        MATCH (u:User)-[:OPENED]->(pr:PullRequest)-[:TOUCHES]->(:File)-[:PART_OF]->(m:Module)
        WHERE m.path IN $mods AND NOT u.login ENDS WITH '[bot]'
        WITH u, count(DISTINCT pr) AS prs, collect(DISTINCT m.name) AS modules,
             collect(DISTINCT pr.number) AS pr_numbers
        RETURN u.login AS login, prs, modules,
               'opened PR #' + toString(pr_numbers[0]) + ' touching ' + modules[0] AS why
        ORDER BY prs DESC LIMIT 5""", {"mods": mods})
    if len(ctx["experts"]) < 5:
        have = {e["login"] for e in ctx["experts"]}
        for r in _rows(db, """
            MATCH (u:User)-[:OPENED]->(pr:PullRequest)-[:TOUCHES]->(:File)
            WHERE NOT u.login ENDS WITH '[bot]'
            RETURN u.login AS login, count(DISTINCT pr) AS prs, [] AS modules,
                   'fallback: active contributor across the repo' AS why
            ORDER BY prs DESC LIMIT 8"""):
            if len(ctx["experts"]) >= 5:
                break
            if r["login"] not in have:
                ctx["experts"].append(r)

    # 5. Similar issues: share a module or a label
    ctx["similar"] = _rows(db, """
        MATCH (i:Item {number: $n})
        MATCH (i)-[:MENTIONS|LABELED]->(x)<-[:MENTIONS|LABELED]-(o:Issue)
        WHERE o <> i AND NOT coalesce(x.name, '') IN $generic
          AND NOT coalesce(x.name, '') STARTS WITH 'version:'
          AND NOT coalesce(x.name, '') STARTS WITH 'status:'
        WITH o, collect(DISTINCT x) AS xs
        WITH o, xs, reduce(s = 0, x IN xs | s + CASE WHEN x:Module THEN 3 ELSE 1 END) AS score
        RETURN o.number AS number, o.title AS title, o.state AS state, score,
               [x IN xs | coalesce(x.name, x.path)] AS via
        ORDER BY score DESC, number DESC LIMIT 5""", {"n": number, "generic": GENERIC_LABELS})

    ctx["notes"] = _rows(db, """
        MATCH (n:Note)-[:ABOUT]->(i:Item {number: $n})
        RETURN n.text AS text, n.author AS author, n.at AS at ORDER BY at""", {"n": number})
    return ctx


def neighborhood(db, number: int, max_paths: int = 60):
    """Paths around an item, for visualization."""
    return db.execute("""
        MATCH (i:Item {number: $n})
        OPTIONAL MATCH p0 = (:User)-[:OPENED]->(i)
        OPTIONAL MATCH p1 = (i)-[:CLOSES|REFERENCES|LABELED|MENTIONS]-()
        WITH i, collect(DISTINCT p0) + collect(DISTINCT p1) AS near
        OPTIONAL MATCH p2 = (i)-[:MENTIONS|CLOSES|REFERENCES]-()-[:PART_OF|TOUCHES]-()-[:TOUCHES|PART_OF]-(:PullRequest)<-[:OPENED]-(:User)
        WITH near, collect(DISTINCT p2)[0..$k] AS far
        OPTIONAL MATCH p3 = (:Note)-[:ABOUT]->(:Item {number: $n})
        RETURN near, far, collect(p3) AS notes""", {"n": number, "k": max_paths})


def export_json(db) -> dict:
    """Dump the whole graph (for the in-browser Relate WASM explorer)."""
    nodes = [{"id": r["id"], "labels": r["labels"], "props": {k: v for k, v in r["props"].items() if k != "body"}}
             for r in _rows(db, "MATCH (n) RETURN id(n) AS id, labels(n) AS labels, properties(n) AS props")]
    rels = _rows(db, "MATCH (a)-[r]->(b) RETURN id(a) AS s, id(b) AS t, type(r) AS type, properties(r) AS props")
    return {"nodes": nodes, "rels": rels}


def experts_for_path(db, path_fragment: str, limit: int = 5):
    return _rows(db, """
        MATCH (u:User)-[:OPENED]->(pr:PullRequest)-[:TOUCHES]->(f:File)
        WHERE f.path CONTAINS $p AND NOT u.login ENDS WITH '[bot]'
        RETURN u.login AS login, count(DISTINCT pr) AS prs, collect(DISTINCT f.path)[0..3] AS sample_files
        ORDER BY prs DESC LIMIT $k""", {"p": path_fragment, "k": limit})


def good_first_issues(db, limit: int = 10):
    """Open issues ranked by how much connected context exists for them."""
    return _rows(db, """
        MATCH (i:Issue {state: 'open'})
        OPTIONAL MATCH (i)-[:MENTIONS]->(m:Module)<-[:PART_OF]-(:File)<-[:TOUCHES]-(pr:PullRequest)
        OPTIONAL MATCH (i)-[:LABELED]->(l:Label)
        WITH i, count(DISTINCT m) AS modules, count(DISTINCT pr) AS related_prs,
             collect(DISTINCT l.name) AS labels
        RETURN i.number AS number, i.title AS title, labels, modules, related_prs
        ORDER BY related_prs DESC, modules DESC LIMIT $k""", {"k": limit})


def add_note(db, number: int, text: str, author: str = "agent"):
    """Agents write what they learned back into the graph."""
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    r = _rows(db, """
        MATCH (i:Item {number: $n})
        CREATE (note:Note {text: $t, author: $a, at: $at})-[:ABOUT]->(i)
        RETURN i.number AS number""", {"n": number, "t": text, "a": author, "at": at})
    db.commit()
    return bool(r)


def read_cypher(db, query: str, limit: int = 50):
    if re.search(r"\b(CREATE|MERGE|DELETE|SET|REMOVE|DROP|LOAD)\b", query, re.I):
        raise ValueError("Only read queries are allowed here.")
    return db.execute(query).fetchmany(limit)
