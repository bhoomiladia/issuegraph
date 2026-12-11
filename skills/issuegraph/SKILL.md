---
name: issuegraph
description: Before working on a GitHub issue in a repository that has an IssueGraph Relate store, get a connected-context briefing (modules, files to read first, who to ask, similar issues, earlier notes) and save what you learn back to the graph.
---

# IssueGraph: work on an issue with connected context

IssueGraph keeps a repository's issues, PRs, files, modules and contributors in a
single-file Relate graph (`store/issuegraph.rl`). Use it before you grep.

## Workflow

1. **Brief yourself first.** Use the MCP tool `issue_context(number)` or run
   `python -m issuegraph context <number>`. Read the `why` line on every suggestion:
   it is the graph path that produced it. Suggestions marked `fallback:` are
   repo-wide guesses, not connections, so trust them less.
2. **Read the "Start reading here" files in order** before searching the codebase.
3. **Check similar issues and linked PRs**: a closed similar issue often has a
   fix PR showing the pattern to follow.
4. **Ask the right person.** If you are stuck, name the top expert from the
   briefing (their `why` line shows the PR that makes them relevant).
5. **Leave memory.** When you find the root cause, a repro step or a dead end,
   call `remember(number, note)` (or `python -m issuegraph note <n> "<text>"`).
   The next session's briefing shows it under "Notes from earlier sessions".

## Going further

- `graph_schema()` then `cypher(query)` for read-only custom questions, for example:
  `MATCH (u:User)-[:OPENED]->(pr:PullRequest)-[:TOUCHES]->(f:File) WHERE f.path CONTAINS 'cart' RETURN u.login, count(pr) ORDER BY count(pr) DESC`
- `starter_issues()` ranks open issues by how much context exists, which helps
  pick something tractable.
- Refresh the graph: `python -m issuegraph ingest owner/repo` (set `GITHUB_TOKEN`).
