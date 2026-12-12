"""Orchestrator: triage -> classify -> verify -> route disagreements to humans. Resumable.

Usage: uv run bug-study-label candidates.jsonl labels.jsonl
Writes one JSON line per issue; items with status 'needs_human' go to the adjudication queue.
"""
import json
import os
import sys
import time
import hashlib

from bug_study_agent import agents

AUDIT_RATE = 0.15  # share of agreed items sampled for human audit (fixed in advance)


def main(cand_path: str, out_path: str) -> None:
    done = set()
    if os.path.exists(out_path):
        done = {json.loads(l)["id"] for l in open(out_path)}
    meta = agents.run_meta()
    with open(out_path, "a") as out:
        for line in open(cand_path):
            rec = json.loads(line)
            if rec["id"] in done:
                continue
            row = {"id": rec["id"], "url": rec["url"], **meta, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
            try:
                t = agents.triage(rec)
                row["triage"] = t.model_dump()
                if t.verdict != "free_threading_bug":
                    row["status"] = "screened_out" if t.confidence == "high" else "needs_human"
                else:
                    label, c_calls = agents.classify(rec)
                    ver, v_calls = agents.verify(rec, label)
                    row.update(label=label.model_dump(), verification=ver.model_dump(),
                               classifier_tools=c_calls, verifier_tools=v_calls)
                    agreed = ver.agrees and ver.proposed_category == label.category
                    row["status"] = "agreed" if agreed else "needs_human"
                    # deterministic audit sample, reproducible from the id
                    row["audit"] = agreed and int(hashlib.sha256(rec["id"].encode()).hexdigest(), 16) % 1000 / 1000 < AUDIT_RATE
            except Exception as e:  # keep going; failures are reviewed by hand
                row.update(status="error", error=repr(e)[:500])
            out.write(json.dumps(row) + "\n")
            out.flush()
            print(rec["id"], row["status"], file=sys.stderr)


def cli() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Run the labelling agent (triage -> classify -> verify). Resumable.")
    ap.add_argument("candidates", help="input candidates.jsonl")
    ap.add_argument("labels", help="output labels.jsonl (appended to; finished ids are skipped)")
    a = ap.parse_args()
    main(a.candidates, a.labels)


if __name__ == "__main__":
    cli()
