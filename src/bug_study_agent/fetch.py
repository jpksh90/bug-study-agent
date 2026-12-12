"""Step 1 (deterministic): candidate issues from the repos of PyO3-dependent crates.

Usage: uv run bug-study-fetch crates.csv candidates.jsonl
crates.csv needs a `crate` column (e.g. the pilot's pyo3_extension_modules_ft_status.csv,
filtered to risk_any == True).
"""
import csv
import json
import re
import sys
import time
import urllib.request

from bug_study_agent.gh_tools import gh_api, get_thread

KEYWORDS = ['"free-threaded"', '"free threading"', "3.13t", "3.14t", "gil_used", '"Already borrowed"',
            "nogil", '"data race"', "segfault", "ThreadSanitizer"]
UA = {"User-Agent": "SDU-research (PyO3 free-threading study)"}


def repo_of(crate: str) -> str | None:
    req = urllib.request.Request(f"https://crates.io/api/v1/crates/{crate}", headers=UA)
    url = json.load(urllib.request.urlopen(req, timeout=30))["crate"].get("repository") or ""
    m = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?(?:/|$)", url)
    return m.group(1) if m else None


def main(crates_csv: str, out_path: str) -> None:
    crates = [r["crate"] for r in csv.DictReader(open(crates_csv))]
    seen = set()
    with open(out_path, "w") as out:
        for crate in crates:
            repo = repo_of(crate)
            time.sleep(1)  # crates.io etiquette
            if not repo or repo in seen:
                continue
            seen.add(repo)
            q = f"repo:{repo} is:issue (" + " OR ".join(KEYWORDS) + ")"
            raw = gh_api("search/issues", params={"q": q, "per_page": "50"})
            time.sleep(2.5)  # search API allows ~30 requests/minute
            if raw.startswith("ERROR"):
                print(crate, repo, raw, file=sys.stderr)
                continue
            for it in json.loads(raw).get("items", []):
                rec = {"id": f"{repo}#{it['number']}", "crate": crate, "repo": repo, "number": it["number"],
                       "title": it["title"], "url": it["html_url"], "thread": get_thread(repo, it["number"])}
                out.write(json.dumps(rec) + "\n")
            print(f"{crate}: {repo} done", file=sys.stderr)


def cli() -> None:
    main(sys.argv[1], sys.argv[2])


if __name__ == "__main__":
    cli()
