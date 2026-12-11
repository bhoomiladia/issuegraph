# IssueGraph — connected context for your first open-source PR

**IssueGraph turns a GitHub repository into a Relate graph so that an agent (or a person) can answer the questions every new contributor has before touching an issue:**

- Which part of the codebase is this issue really about?
- Which files should I read first?
- Which PRs already touched this, and who wrote them? Who should I ask?
- Has something similar been reported or fixed before?
- What did I (or my agent) figure out last session?

A keyword search over issues can't answer these. The answers live in the **relationships**: issue → module → files → PRs → people. IssueGraph stores those relationships in [Relate](https://neo4j.com/labs/genai-ecosystem/relate/), Neo4j's embedded graph database, and exposes them as a CLI and an **MCP server**.

Built for the [Relate by Neo4j Hackathon](https://relate.devpost.com) · theme *Context, connected*.

![Graph for medusajs/medusa issue #16978](docs/screenshot.png)

---

## Try it in 60 seconds (no GitHub token, no network needed)

The repo ships with a **pre-built Relate store** for [`medusajs/medusa`](https://github.com/medusajs/medusa) (301 recent issues/PRs, 235 files, 67 contributors) plus the raw JSON it was built from.

```bash
git clone https://github.com/Harshraj9142/issuegraph && cd issuegraph
pip install -r requirements.txt          # relate-db, requests, mcp, neo4j-viz

python -m issuegraph stats               # what's in the graph
python -m issuegraph context 16978       # contributor briefing for an issue
python -m issuegraph starters            # open issues with the most context around them
python -m issuegraph experts packages/modules/payment
python -m issuegraph viz 16978           # writes docs/issue-16978.html — open it in a browser
python -m issuegraph cypher "MATCH (u:User)-[:OPENED]->(pr:PullRequest)-[:CLOSES]->(i:Issue) RETURN u.login, pr.number, i.number LIMIT 5"
```

Example output:

```
#16978  [Bug]: getWebhookActionAndData crashes with TypeError on non-string provider  [open]
labels: requires-team, version: 2.0, status: needs triaging, type: bug, good first issue

── Modules involved
   packages/modules/payment  (4 recent PRs)
── Start reading here
   packages/modules/payment/src/services/payment-module.ts  (3 PRs, churn 21)
   packages/modules/payment/integration-tests/__tests__/services/payment-module/index.spec.ts  (2 PRs, churn 64)
── Ask these people
   @NicolasGorga  (2 PRs in payment)
   @Zeyusss  (1 PRs in payment)
── Similar issues
   #18245 [open] [Bug]: A refund one minor unit over the captured amount is accepted …  (via payment)
   #18118 [closed] [Bug]: Creating a payment session for a non-existent payment collection returns 500 …
```

The whole database is one file, `store/issuegraph.rl`. Open it from any Relate client:

```python
import relate
db = relate.connect("store/issuegraph.rl", read_only=True)
db.execute("""MATCH (m:Module)<-[:PART_OF]-(:File)<-[:TOUCHES]-(pr)
              RETURN m.path, count(DISTINCT pr) AS prs ORDER BY prs DESC LIMIT 10""").fetchall()
```

### Build your own repo's graph

```bash
export GITHUB_TOKEN=...                  # optional; unauthenticated GitHub allows 60 requests/hour
python -m issuegraph ingest owner/repo --pages 3 --pr-files 50
python -m issuegraph ingest medusajs/medusa --issue 16978   # also pull a specific older issue
python -m issuegraph build owner/repo    # rebuild offline from data/raw/ cache
```

---

## Use it from an agent (MCP)

`mcp_server.py` serves the graph over MCP (stdio). Add it to Claude Desktop / Claude Code / Cursor:

```json
{
  "mcpServers": {
    "issuegraph": {
      "command": "python3",
      "args": ["/absolute/path/to/issuegraph/mcp_server.py"]
    }
  }
}
```

| Tool | What the agent gets |
|---|---|
| `issue_context(number)` | Linked PRs, modules, files to read first, experts, similar issues, earlier notes |
| `experts_for_path(path_fragment)` | People whose recent PRs touched matching files |
| `starter_issues()` | Open issues ranked by how much connected context exists |
| `remember(number, note)` | Writes a `:Note` node linked to the issue: **agent memory that persists in the store** |
| `graph_schema()` / `cypher(query)` | The schema plus read-only Cypher for anything else |

Typical agent loop: `starter_issues` → `issue_context(n)` → read the suggested files → fix → `remember(n, "root cause was …")`. The next session (or a teammate's agent) starts from that note, because it is a node in the same graph.

---

## What connects to what

```
(:User)-[:OPENED]->(:Issue | :PullRequest)            both also labeled :Item
(:Item)-[:LABELED]->(:Label)
(:PullRequest)-[:TOUCHES {additions, deletions}]->(:File)-[:PART_OF]->(:Module)
(:PullRequest)-[:CLOSES]->(:Item)                     parsed from "fixes #123" / "closes #123"
(:Item)-[:REFERENCES]->(:Item)                        "#123" and issue/PR URLs in titles and bodies
(:Issue)-[:MENTIONS {keyword}]->(:Module)             module name appears in the issue text
(:Note)-[:ABOUT]->(:Item)                             written back by agents and the CLI
(:Item)-[:IN_REPO]->(:Repo)
```

The key move is the `MENTIONS` edge. A fresh issue has no linked PR yet, but once it's connected to a module, a 4-hop traversal reaches the people and files around it:

```cypher
// "Who should I ask about issue 16978?"
MATCH (:Issue {number: 16978})-[:MENTIONS]->(m:Module)
      <-[:PART_OF]-(:File)<-[:TOUCHES]-(pr:PullRequest)<-[:OPENED]-(u:User)
WHERE NOT u.login ENDS WITH '[bot]'
RETURN u.login, count(DISTINCT pr) AS prs ORDER BY prs DESC
```

Similar issues are scored by shared neighbours, with a shared module worth 3 and a shared specific label worth 1. Generic labels such as `version:*`, `status:*` and `type: bug` are ignored. All queries are in [`issuegraph/graph.py`](issuegraph/graph.py).

---

## How and why we use Relate

**Mode: single file** (`store/issuegraph.rl`, opened with `relate.connect("store/issuegraph.rl")`).

Why this mode and not the others:

- **Not in-memory:** the graph is the product. Agent notes written through `remember()` have to survive between sessions, and judges and teammates need to inspect the same graph.
- **Single file, not a directory:** one file is committed to git and attached to a release, and cloning the repo gives you the full database. That's the "share it or check it into GitHub" workflow Relate is built for. A single file has no lock or WAL files to keep out of git and nothing to export or import. One repository maps to one `.rl` file, so an agent can be handed exactly the graph for the repo it is working on.
- **Read-only opens for queries:** the CLI and every MCP read tool open the store with `read_only=True`, so several agent tools can read safely while only `remember()`/`note` take the writer.
- **Embedded:** the MCP server *is* the database process. Building 650 nodes and ~2,000 relationships from the cache takes about 0.2 s, which makes it cheap to rebuild per repo.

**Reproducibility:** `data/raw/` holds the exact GitHub API responses used, so `python -m issuegraph build medusajs/medusa` rebuilds the identical store offline.

---

## Project layout

```
issuegraph/
  github.py      GitHub REST fetch + JSON cache
  graph.py       schema, build (UNWIND/MERGE batches), all context queries
  viz.py         neo4j-viz HTML rendering via relate.viz.to_visualization_graph
  __main__.py    CLI
mcp_server.py    MCP server (works with mcp 1.x FastMCP and 2.x MCPServer)
store/issuegraph.rl     persistent single-file Relate store (inspect me)
data/raw/medusajs__medusa/ cached GitHub responses
docs/          rendered graph + screenshot
```

## Limits and next steps

- Issue → module linking is keyword-based. Next steps: embeddings with Relate vectors, and stack-trace path extraction.
- The sample is the most recent ~300 items. Run `ingest` with a token for deeper history.
- Multi-repo graphs (the same `User` across repos) need only a `repo` property on items.

MIT licensed · Built by [Harsh Raj](https://github.com/Harshraj9142)
