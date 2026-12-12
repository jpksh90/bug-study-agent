"""Read-only GitHub access through the authenticated `gh` CLI (no shell, list arguments only)."""
import json
import subprocess

MAX_CHARS = 20_000


def gh_api(path: str, accept: str | None = None, params: dict | None = None) -> str:
    cmd = ["gh", "api", "-X", "GET", path]
    if accept:
        cmd += ["-H", f"Accept: {accept}"]
    for k, v in (params or {}).items():
        cmd += ["-f", f"{k}={v}"]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        return f"ERROR: {out.stderr.strip()[:500]}"
    return out.stdout


def _trim(s: str) -> str:
    return s if len(s) <= MAX_CHARS else s[:MAX_CHARS] + f"\n...[truncated {len(s) - MAX_CHARS} chars]"


def get_thread(repo: str, number: int) -> str:
    issue = json.loads(gh_api(f"repos/{repo}/issues/{number}"))
    comments = json.loads(gh_api(f"repos/{repo}/issues/{number}/comments", params={"per_page": "100"}))
    parts = [f"# {issue['title']}\n(state: {issue['state']}, author: {issue['user']['login']})\n\n{issue.get('body') or ''}"]
    for c in comments:
        parts.append(f"--- comment by {c['user']['login']} ---\n{c.get('body') or ''}")
    return _trim("\n\n".join(parts))


def find_linked_prs(repo: str, number: int) -> str:
    raw = gh_api(f"repos/{repo}/issues/{number}/timeline", params={"per_page": "100"})
    if raw.startswith("ERROR"):
        return raw
    prs = []
    for ev in json.loads(raw):
        src = (ev.get("source") or {}).get("issue") or {}
        if ev.get("event") == "cross-referenced" and src.get("pull_request"):
            prs.append(f"{src['repository_url'].split('repos/')[-1]}#{src['number']}: {src['title']}")
        if ev.get("event") in ("closed", "referenced") and ev.get("commit_id"):
            prs.append(f"commit {ev['commit_id']}")
    return "\n".join(prs) or "No linked PRs or commits found."


def get_pr_diff(repo: str, pr: int) -> str:
    return _trim(gh_api(f"repos/{repo}/pulls/{pr}", accept="application/vnd.github.diff"))


def get_commit_diff(repo: str, sha: str) -> str:
    return _trim(gh_api(f"repos/{repo}/commits/{sha}", accept="application/vnd.github.diff"))


def read_file(repo: str, path: str, ref: str = "HEAD") -> str:
    return _trim(gh_api(f"repos/{repo}/contents/{path}", accept="application/vnd.github.raw", params={"ref": ref}))


# Tool definitions exposed to the agents
TOOLS = [
    {"name": "find_linked_prs", "description": "List PRs and commits linked to an issue.",
     "input_schema": {"type": "object", "properties": {"repo": {"type": "string"}, "number": {"type": "integer"}},
                      "required": ["repo", "number"]}},
    {"name": "get_pr_diff", "description": "Get the unified diff of a pull request.",
     "input_schema": {"type": "object", "properties": {"repo": {"type": "string"}, "pr": {"type": "integer"}},
                      "required": ["repo", "pr"]}},
    {"name": "get_commit_diff", "description": "Get the unified diff of a commit.",
     "input_schema": {"type": "object", "properties": {"repo": {"type": "string"}, "sha": {"type": "string"}},
                      "required": ["repo", "sha"]}},
    {"name": "read_file", "description": "Read a source file from the repository at a ref (default HEAD).",
     "input_schema": {"type": "object", "properties": {"repo": {"type": "string"}, "path": {"type": "string"},
                                                       "ref": {"type": "string"}},
                      "required": ["repo", "path"]}},
]
DISPATCH = {"find_linked_prs": find_linked_prs, "get_pr_diff": get_pr_diff,
            "get_commit_diff": get_commit_diff, "read_file": read_file}
