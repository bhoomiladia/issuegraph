# IssueGraph — connected context for your first open-source PR

**IssueGraph turns a GitHub repository into a Relate graph so that an agent (or a person) can answer the questions every new contributor has before touching an issue:**

- Which part of the codebase is this issue really about?
- Which files should I read first?
- Which PRs already touched this, and who wrote them? Who should I ask?
- Has something similar been reported or fixed before?
- What did I (or my agent) figure out last session?

A keyword search over issues can't answer these. The answers live in the **relationships**: issue → module → files → PRs → people. IssueGraph stores those relationships in [Relate](https://neo4j.com/labs/genai-ecosystem/relate/), Neo4j's embedded graph database, and exposes them as a CLI and an **MCP server**.

Built for the [Relate by Neo4j Hackathon](https://relate.devpost.com) · theme *Context, connected*.

### ▶ Live demo: **https://bhoomiladia.github.io/issuegraph/**
Relate compiled to WebAssembly runs **inside your browser tab**: the whole graph, the briefings, a Cypher console, and a "time machine" that replays any fixed issue as it looked before its fix. No server, nothing to install.

![IssueGraph browser explorer](docs/explorer.png)

🎬 **Demo video (57 s):** [docs/demo.mp4](docs/demo.mp4)

### What makes it different

| | |
|---|---|
| **Every suggestion explains itself** | Each module, file and person comes with a `why` line, the graph path behind it (`in payment, changed by PR #18201 and 2 more`). Repo-wide guesses are labelled `fallback:` instead of passed off as connections. |
| **Measured, not claimed** | A backtest hides each fixing PR and checks whether the briefing would have pointed to the code the real fix touched. IssueGraph found a changed file **42% of the time vs 0%** for a popularity baseline ([results](#does-it-actually-work-backtest)). |
| **Time machine in the browser** | Relate transactions in WASM: `begin()` → `DETACH DELETE` the fix PR → re-run the briefing → `rollback()`. You can watch a prediction before the fix existed and check it against what actually happened. |
| **Agents remember** | The MCP `remember()` tool writes `:Note` nodes into the same `.rl` file, so the next session (or a teammate's agent) starts from them. A ready-made agent skill is in [`skills/issuegraph/SKILL.md`](skills/issuegraph/SKILL.md). |
| **One file, three runtimes** | The same graph runs from Python (CLI + MCP), as a committed single `.rl` file, and as WASM in the browser. |

---

## Try it in 60 seconds (no GitHub token, no network needed)

The repo ships with a **pre-built Relate store** for [`medusajs/medusa`](https://github.com/medusajs/medusa) (301 recent issues/PRs, 210 files, 67 contributors) plus the raw JSON it was built from.

```bash
git clone https://github.com/bhoomiladia/issuegraph && cd issuegraph
pip install -r requirements.txt          # relate-db, requests, mcp, neo4j-viz

python -m issuegraph stats               # what's in the graph
python -m issuegraph context 16978       # contributor briefing for an issue
python -m issuegraph starters            # open issues with the most context around them
python -m issuegraph experts packages/modules/payment
python -m issuegraph viz 16978           # writes docs/issue-16978.html — open it in a browser
python -m issuegraph backtest medusajs/medusa   # replay fixed issues with the fix hidden
python -m issuegraph cypher "MATCH (u:User)-[:OPENED]->(pr:PullRequest)-[:CLOSES]->(i:Issue) RETURN u.login, pr.number, i.number LIMIT 5"
```

Example output:

```
#16978  [Bug]: getWebhookActionAndData crashes with TypeError on non-string provider  [open]
labels: requires-team, version: 2.0, status: needs triaging, type: bug, good first issue

── Modules involved
   packages/modules/payment  (4 recent PRs)
      why: issue text mentions "payment"
── Start reading here
   packages/modules/payment/src/services/payment-module.ts  (3 PRs, churn 21)
      why: in payment, changed by PR #18201 and 2 more
   packages/modules/payment/integration-tests/__tests__/services/payment-module/index.spec.ts  (2 PRs, churn 64)
      why: in payment, changed by PR #18241 and 1 more
── Ask these people
   @NicolasGorga  (2 PRs)
      why: opened PR #18241 touching payment
   @Zeyusss  (1 PRs)
      why: opened PR #18201 touching payment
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

Run the browser explorer locally: `python -m http.server -d docs 8000` and open http://localhost:8000 (or use the [live demo](https://bhoomiladia.github.io/issuegraph/)).

---

## Does it actually work? (backtest)

For every issue that a PR in the graph closes, `python -m issuegraph backtest` rebuilds the Relate graph **without the fixing PR**, as if the issue were brand new. It asks for a briefing and compares that with what the real fix touched:

| metric | what counts as a hit | IssueGraph | Popularity baseline |
|---|---|---|---|
| module@3 | a top-3 module contains a file the fix changed | **9/12 (75%)** | 8/12 (67%) |
| file@8 | a top-8 "start reading here" file was changed by the fix | **5/12 (42%)** | 0/12 (0%) |
| expert@5 | the person who wrote the fix is in the top-5 "ask these people" | **6/7 (86%)** | 6/7 (86%) |

*Popularity = the repo's most-changed modules, files and authors, which is what you'd guess without the issue's connections. 12 issue→fix pairs on medusajs/medusa; expert@5 counts human-written fixes only. The sample is small and the numbers are shown as measured. Full per-issue results are in [`docs/backtest.json`](docs/backtest.json).*

The file result is the one that matters to a newcomer. Popularity names the repo's busiest files, which almost never contain the fix. The graph narrows down to the issue's own module first.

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

**Agent skill:** copy [`skills/issuegraph/`](skills/issuegraph/SKILL.md) into your agent's skills folder (for example `~/.claude/skills/`) so it knows the workflow: brief, read, ask, remember.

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
- **Embedded:** the MCP server *is* the database process. Building 624 nodes and ~1,950 relationships from the cache takes about 0.2 s, which makes it cheap to rebuild per repo.

**In the browser:** `docs/graph.json` is exported from the `.rl` store (`python -m issuegraph export`) and loaded into `@relate/relate-wasm` with batched `UNWIND … CREATE` plus an index on node ids, in about 0.5 s. The page runs the same briefing Cypher as the Python package. Its time machine uses Relate's explicit transactions (`begin` / `rollback`), so the hypothetical never touches the real graph.

**Reproducibility:** `data/raw/` holds the exact GitHub API responses used, so `python -m issuegraph build medusajs/medusa` rebuilds the identical store offline.

---

## Project layout

```
issuegraph/
  github.py      GitHub REST fetch + JSON cache
  graph.py       schema, build (UNWIND/MERGE batches), all context queries
  viz.py         neo4j-viz HTML rendering via relate.viz.to_visualization_graph
  backtest.py    hide-the-fix evaluation vs popularity baseline
  __main__.py    CLI
mcp_server.py    MCP server (works with mcp 1.x FastMCP and 2.x MCPServer)
store/issuegraph.rl     persistent single-file Relate store (inspect me)
data/raw/medusajs__medusa/ cached GitHub responses
docs/          browser explorer (index.html + Relate WASM in vendor/), graph.json, backtest.json
skills/issuegraph/SKILL.md   agent skill
```

## Limits and next steps

- Issue → module linking is keyword-based. Next steps: embeddings with Relate vectors, and stack-trace path extraction.
- The sample is the most recent ~300 items. Run `ingest` with a token for deeper history.
- Multi-repo graphs (the same `User` across repos) need only a `repo` property on items.

MIT licensed · Built by [@bhoomiladia](https://github.com/bhoomiladia)
