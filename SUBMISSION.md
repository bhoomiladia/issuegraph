# Devpost submission kit

## Name
IssueGraph — connected context for your first open-source PR

## Tagline (≤200 chars)
Turn any GitHub repo into a Relate graph so your agent knows which module an issue lives in, which files to read first, who to ask, and what it learned last time. CLI + MCP.

## About the project

### Inspiration
Picking a "good first issue" is easy. Knowing where to start is the hard part. Before writing one line you need to know which part of the codebase the issue touches, which files matter, which recent PRs changed them, and who to ask. Coding agents have the same problem: they grep, guess, and forget everything between sessions. That context is not in any single issue. It sits in the relationships between issues, PRs, files, modules and people.

### What it does
IssueGraph ingests a repo's recent issues, PRs and changed files into a Relate graph:
`User -OPENED-> Issue/PR`, `PR -TOUCHES-> File -PART_OF-> Module`, `PR -CLOSES-> Issue`, `Item -REFERENCES-> Item`, `Issue -MENTIONS-> Module`, `Note -ABOUT-> Issue`.

For any issue it returns a briefing: linked PRs, the modules involved, the files to read first (ranked by recent PR activity and churn), the people who recently changed that code, similar issues scored by shared modules and labels, and notes from earlier sessions. Agents get the same briefing through an MCP server, and they can write what they learned back into the graph with `remember()`.

Demo on medusajs/medusa: issue #16978 has no linked PR, but the graph connects it to `packages/modules/payment`. From there a 4-hop traversal reaches `payment-module.ts`, its integration tests, and the two contributors who touched them most recently.

### How we built it
- **Relate** (relate-db 1.6, Python, embedded) as the only database. Single-file `.rl` store committed to the repo.
- Batched `UNWIND … MERGE` ingest from cached GitHub REST JSON (rebuild is offline and deterministic, ~0.2 s).
- Context queries are multi-hop Cypher: variable relationship types, scoring with `reduce`, read-only connections for every query path.
- MCP server (Python `mcp` SDK) with 6 tools, including a write tool for agent memory.
- `relate.viz` + neo4j-viz for the interactive per-issue graph.

### How we use Relate, and why single-file mode
The graph is meant to be shared and kept, so in-memory was out. A single `.rl` file can be checked into git, so cloning the repo gives you the database. It has no server and no lock/WAL files to ignore, and it maps one-to-one to a repository, so an agent can be handed exactly the graph for the repo it is working on. Queries open read-only, and only `remember()` takes the writer.

### Challenges
Linking brand-new issues (no PR yet) to code. We solved it with a `MENTIONS` edge from issue text to module names, then let the graph do the rest. Generic labels (`version: 2.0`, `type: bug`) drowned out similarity until we weighted shared modules 3× and ignored them.

### What's next
Relate vector search for issue↔module linking, stack-trace path extraction, multi-repo graphs, and a WASM browser version.

## Built with
relate, neo4j, cypher, python, mcp, github-api, neo4j-viz

## Video script (≈90 s)
1. **(0–10 s)** "Your agent picks up an issue. Where does it start?" Show issue #16978 on GitHub.
2. **(10–35 s)** `python -m issuegraph context 16978`: point at module → files → people → similar issues.
3. **(35–55 s)** Open `docs/issue-16978.html` and drag the graph: issue → payment module → files → PRs → people.
4. **(55–75 s)** In Claude Desktop with the MCP server: "Use issuegraph to brief me on issue 16978". Then "remember that…", and re-run `context` to show the Note.
5. **(75–90 s)** "One `.rl` file in the repo. Clone it, query it, no server." Show `ls store/` and the README.
