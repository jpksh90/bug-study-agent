"""Local web GUI: dashboard, human review queue (adjudication, audit, blind calibration) and run control.

Usage: uv run bug-study-app [--labels labels.jsonl] [--port 8765]
Then open http://127.0.0.1:8765 . Binds to localhost only.
"""
import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter

from flask import Flask, Response, jsonify, request, send_from_directory
from sklearn.metrics import cohen_kappa_score

import yaml

PKG = os.path.dirname(os.path.abspath(__file__))  # bundled files: codebook, static UI
HERE = os.getcwd()  # user data: .env, candidates/labels, adjudications, run.log
app = Flask(__name__, static_folder=os.path.join(PKG, "static"))
ARGS = None
ADJ_PATH = os.path.join(HERE, "adjudications.jsonl")
RUN_LOG = os.path.join(HERE, "run.log")
RUN = {"proc": None, "step": None, "started": None}
SAFE_NAME = re.compile(r"^[\w.-]{1,100}$")


def codebook():
    return yaml.safe_load(open(os.path.join(PKG, "codebook.yaml")))


def load_jsonl(path):
    if not os.path.exists(path):
        return []
    out = []
    for line in open(path):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def labels():
    return load_jsonl(ARGS.labels)


_CAND = {"mtime": None, "data": {}}


def candidates():
    path = ARGS.candidates
    if not os.path.exists(path):
        return {}
    m = os.path.getmtime(path)
    if _CAND["mtime"] != m:
        _CAND.update(mtime=m, data={r["id"]: r for r in load_jsonl(path)})
    return _CAND["data"]


def adjudications():
    return load_jsonl(ADJ_PATH)


def kappa(a, b):
    if len(a) < 2:
        return None
    if len(set(a) | set(b)) == 1:
        return 1.0
    return round(float(cohen_kappa_score(a, b)), 3)


def human_final():
    """Per id and mode: final human label. Two coders who disagree make the item 'conflict'."""
    by = {}
    for a in adjudications():
        by.setdefault((a["id"], a["mode"]), {})[a["coder"]] = a["category"]  # latest per coder wins
    final = {}
    for (iid, mode), coders in by.items():
        vals = set(coders.values())
        final.setdefault(iid, {})[mode] = {"coders": coders, "final": vals.pop() if len(vals) == 1 else "conflict"}
    return final


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/codebook")
def api_codebook():
    return jsonify(codebook())


@app.get("/api/items")
def api_items():
    hf = human_final()
    items = []
    for r in labels():
        items.append({"id": r["id"], "url": r.get("url"), "status": r.get("status"), "audit": r.get("audit", False),
                      "agent_category": (r.get("label") or {}).get("category"),
                      "verifier_category": (r.get("verification") or {}).get("proposed_category"),
                      "triage": (r.get("triage") or {}).get("verdict"),
                      "human": hf.get(r["id"], {})})
    return jsonify(items)


@app.get("/api/item")
def api_item():
    iid = request.args.get("id")
    for r in labels():
        if r["id"] == iid:
            c = candidates().get(iid, {})
            return jsonify({"row": r, "thread": c.get("thread"), "title": c.get("title"),
                            "human": human_final().get(iid, {}),
                            "history": [a for a in adjudications() if a["id"] == iid]})
    return jsonify({"error": "not found"}), 404


@app.post("/api/adjudicate")
def api_adjudicate():
    d = request.get_json(force=True)
    cats = {c["id"] for c in codebook()["categories"]} | {"not_a_bug", "unclear"}
    if d.get("category") not in cats or d.get("mode") not in ("adjudication", "audit", "calibration"):
        return jsonify({"error": "invalid category or mode"}), 400
    coder = str(d.get("coder", "")).strip()[:40]
    if not coder:
        return jsonify({"error": "coder name required"}), 400
    rec = {"id": d["id"], "coder": coder, "mode": d["mode"], "category": d["category"],
           "note": str(d.get("note", ""))[:2000], "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
    with open(ADJ_PATH, "a") as f:
        f.write(json.dumps(rec) + "\n")
    return jsonify({"ok": True})


@app.get("/api/metrics")
def api_metrics():
    rows = labels()
    lab = [r for r in rows if "label" in r and "verification" in r]
    a = [r["label"]["category"] for r in lab]
    b = [r["verification"]["proposed_category"] for r in lab]
    cats = sorted(set(a) | set(b))
    matrix = [[sum(1 for x, y in zip(a, b) if x == ci and y == cj) for cj in cats] for ci in cats]
    hf = human_final()
    by_id = {r["id"]: r for r in lab}

    # human-human agreement on blind calibration items coded by exactly two coders
    hh_a, hh_b = [], []
    for iid, modes in hf.items():
        cal = modes.get("calibration")
        if cal and len(cal["coders"]) >= 2:
            v = list(cal["coders"].values())[:2]
            hh_a.append(v[0]); hh_b.append(v[1])

    # agent vs human consensus on calibration
    ah = [(m["calibration"]["final"], by_id[iid]["label"]["category"], by_id[iid]["verification"]["proposed_category"])
          for iid, m in hf.items() if "calibration" in m and m["calibration"]["final"] != "conflict" and iid in by_id]

    audits = [(m["audit"]["final"], by_id[iid]["label"]["category"]) for iid, m in hf.items()
              if "audit" in m and m["audit"]["final"] != "conflict" and iid in by_id]
    pending = sum(1 for r in rows if (r.get("status") == "needs_human" and "adjudication" not in hf.get(r["id"], {}))
                  or (r.get("audit") and "audit" not in hf.get(r["id"], {})))
    return jsonify({
        "status_counts": dict(Counter(r.get("status") for r in rows)), "total": len(rows),
        "agent_agent": {"n": len(a), "kappa": kappa(a, b),
                        "disagreement": round(sum(x != y for x, y in zip(a, b)) / len(a), 3) if a else None},
        "confusion": {"labels": cats, "matrix": matrix},
        "human_human": {"n": len(hh_a), "kappa": kappa(hh_a, hh_b)},
        "agent_human": {"n": len(ah), "classifier_kappa": kappa([x[0] for x in ah], [x[1] for x in ah]),
                        "verifier_kappa": kappa([x[0] for x in ah], [x[2] for x in ah])},
        "audit": {"n": len(audits), "precision": round(sum(h == c for h, c in audits) / len(audits), 3) if audits else None},
        "pending_human": pending,
        "category_counts": dict(Counter(a)),
        "meta": {k: lab[0].get(k) for k in ("classifier_model", "verifier_model", "prompt_hash", "codebook_version")} if lab else {},
    })


@app.get("/api/export/human.csv")
def export_human():
    """Final human labels (calibration first, then adjudication), conflicts left out. Feeds evaluate.py."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "human_category", "source"])
    for iid, modes in human_final().items():
        for mode in ("calibration", "adjudication", "audit"):
            if mode in modes and modes[mode]["final"] != "conflict":
                w.writerow([iid, modes[mode]["final"], mode])
                break
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=human.csv"})


@app.get("/api/llm")
def api_llm_get():
    from bug_study_agent import llm
    cfg = llm.load_config()
    for role, c in cfg["roles"].items():
        c["key_status"] = llm.key_source(c.get("api_key_env") or "")
    return jsonify(cfg)


@app.post("/api/llm")
def api_llm_save():
    from bug_study_agent import llm
    d = request.get_json(force=True).get("roles", {})
    roles = {}
    for role in llm.ROLES:
        c = d.get(role) or {}
        provider = c.get("provider")
        if provider not in ("anthropic", "openai_compatible"):
            return jsonify({"error": f"{role}: unknown provider"}), 400
        model = str(c.get("model", "")).strip()
        base_url = str(c.get("base_url", "")).strip()
        env = str(c.get("api_key_env", "")).strip()
        structured = c.get("structured", "json_schema")
        if not model:
            return jsonify({"error": f"{role}: model is required"}), 400
        if provider == "openai_compatible" and not re.match(r"^https?://", base_url):
            return jsonify({"error": f"{role}: base_url must start with http:// or https://"}), 400
        if env and not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", env):
            return jsonify({"error": f"{role}: api_key_env must be an environment variable NAME, not a key"}), 400
        if structured not in ("json_schema", "json_object", "prompt"):
            return jsonify({"error": f"{role}: unknown structured mode"}), 400
        roles[role] = {"provider": provider, "model": model, "base_url": base_url, "api_key_env": env,
                       "structured": structured, "tools": bool(c.get("tools", True))}
    header = "".join(l for l in open(llm.CONFIG_PATH) if l.startswith("#"))
    with open(llm.CONFIG_PATH, "w") as f:
        f.write(header + "\n" + yaml.safe_dump({"roles": roles}, sort_keys=False))
    return jsonify({"ok": True})


@app.post("/api/llm/test")
def api_llm_test():
    from bug_study_agent import llm
    role = request.get_json(force=True).get("role")
    if role not in llm.ROLES:
        return jsonify({"error": "unknown role"}), 400
    try:
        return jsonify({"ok": True, "reply": llm.test_role(role), "model": llm.describe(role)})
    except Exception as e:
        return jsonify({"ok": False, "error": repr(e)[:600]})


@app.post("/api/run")
def api_run():
    if RUN["proc"] and RUN["proc"].poll() is None:
        return jsonify({"error": "a run is already in progress"}), 409
    d = request.get_json(force=True)
    step, src, dst = d.get("step"), d.get("input", ""), d.get("output", "")
    if not (SAFE_NAME.match(src) and SAFE_NAME.match(dst)):
        return jsonify({"error": "use plain file names in the tool folder"}), 400
    script = {"fetch": "bug_study_agent.fetch", "label": "bug_study_agent.run"}.get(step)
    if not script:
        return jsonify({"error": "unknown step"}), 400
    if not os.path.exists(os.path.join(HERE, src)):
        return jsonify({"error": f"{src} not found in the tool folder"}), 400
    log = open(RUN_LOG, "w")
    RUN.update(proc=subprocess.Popen([sys.executable, "-m", script, src, dst], cwd=HERE, stdout=log,
                                     stderr=subprocess.STDOUT), step=step, started=time.strftime("%H:%M:%S"))
    return jsonify({"ok": True})


@app.post("/api/stop")
def api_stop():
    if RUN["proc"] and RUN["proc"].poll() is None:
        RUN["proc"].terminate()
    return jsonify({"ok": True})


@app.get("/api/run/status")
def api_run_status():
    p = RUN["proc"]
    tail = ""
    if os.path.exists(RUN_LOG):
        tail = "".join(open(RUN_LOG, errors="ignore").readlines()[-40:])
    return jsonify({"running": bool(p and p.poll() is None), "step": RUN["step"], "started": RUN["started"],
                    "exit": p.poll() if p else None, "log": tail,
                    "files": sorted(f for f in os.listdir(HERE) if f.endswith((".csv", ".jsonl")))})


def main() -> None:
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default="labels.jsonl")
    ap.add_argument("--candidates", default="candidates.jsonl")
    ap.add_argument("--port", type=int, default=8765)
    ARGS = ap.parse_args()
    for k in ("labels", "candidates"):
        v = getattr(ARGS, k)
        setattr(ARGS, k, v if os.path.isabs(v) else os.path.join(HERE, v))
    app.run(host="127.0.0.1", port=ARGS.port, debug=False)


if __name__ == "__main__":
    main()
