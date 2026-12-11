"""Fetch issues, pull requests and changed files from the GitHub REST API.

Every response is cached as JSON under data/raw/<owner>__<repo>/ so the graph
can be rebuilt offline (judges don't need a token or network access).
Unauthenticated GitHub allows 60 requests/hour; set GITHUB_TOKEN for more.
"""

import json
import os
import time
from pathlib import Path

import requests

API = "https://api.github.com"


def _session():
    s = requests.Session()
    s.headers["Accept"] = "application/vnd.github+json"
    s.headers["User-Agent"] = "issuegraph-relate-hackathon"
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        s.headers["Authorization"] = f"Bearer {token}"
    return s


def _get(session, url, params=None):
    r = session.get(url, params=params, timeout=30)
    if r.status_code == 403 and r.headers.get("X-RateLimit-Remaining") == "0":
        reset = int(r.headers.get("X-RateLimit-Reset", "0"))
        raise SystemExit(
            f"GitHub rate limit hit (resets at {time.ctime(reset)}). "
            "Set GITHUB_TOKEN or rebuild from cache with --offline."
        )
    r.raise_for_status()
    return r.json()


def cache_dir(repo: str, root: Path) -> Path:
    d = root / "raw" / repo.replace("/", "__")
    d.mkdir(parents=True, exist_ok=True)
    return d


def fetch(repo: str, root: Path, pages: int = 2, max_pr_files: int = 40,
          extra_issues=()):
    """Download recent issues+PRs and the files each recent PR touched."""
    s = _session()
    out = cache_dir(repo, root)
    items = []
    for page in range(1, pages + 1):
        batch = _get(s, f"{API}/repos/{repo}/issues",
                     {"state": "all", "per_page": 100, "page": page,
                      "sort": "created", "direction": "desc"})
        items.extend(batch)
        print(f"  issues page {page}: {len(batch)} items")
        if len(batch) < 100:
            break
    have = {i["number"] for i in items}
    for n in extra_issues:
        if n not in have:
            items.append(_get(s, f"{API}/repos/{repo}/issues/{n}"))
            print(f"  fetched extra #{n}")
    (out / "items.json").write_text(json.dumps(items))

    pr_files = {}
    prs = [i for i in items if "pull_request" in i][:max_pr_files]
    for i, pr in enumerate(prs, 1):
        n = pr["number"]
        files = _get(s, f"{API}/repos/{repo}/pulls/{n}/files", {"per_page": 100})
        pr_files[str(n)] = [
            {"filename": f["filename"], "additions": f.get("additions", 0),
             "deletions": f.get("deletions", 0), "status": f.get("status")}
            for f in files
        ]
        print(f"  PR files {i}/{len(prs)} (#{n}: {len(files)} files)")
    (out / "pr_files.json").write_text(json.dumps(pr_files))
    return load(repo, root)


def load(repo: str, root: Path):
    d = cache_dir(repo, root)
    items = json.loads((d / "items.json").read_text())
    pr_files = json.loads((d / "pr_files.json").read_text())
    return items, pr_files
