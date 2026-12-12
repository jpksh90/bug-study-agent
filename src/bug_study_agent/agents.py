"""Steps 2-4: triage, classifier and verifier agents. Models come from llm_config.yaml (any provider)."""
import hashlib
import json

import yaml

from bug_study_agent import llm
from bug_study_agent.schemas import CODEBOOK, Label, Triage, Verification

CODEBOOK_TEXT = yaml.safe_dump(CODEBOOK, sort_keys=False)

EVIDENCE_RULE = ("Every claim must be backed by a verbatim quote copied from the material you were given or "
                 "fetched with a tool. Never paraphrase inside a quote. If you cannot find evidence, lower your "
                 "confidence or answer 'unclear' / 'other'.")

TRIAGE_SYSTEM = ("You screen GitHub issues from Rust crates that expose Python extensions via PyO3. Decide whether "
                 "the issue reports a real bug caused by running on free-threaded CPython (no GIL) or by multiple "
                 "threads using the extension. " + EVIDENCE_RULE)

CLASSIFIER_SYSTEM = ("You classify free-threading bugs in PyO3 extensions with this codebook:\n\n" + CODEBOOK_TEXT +
                     "\nUse the tools, when available, to open linked PRs, fix commits and source files, and base "
                     "the category on the code, not only on the discussion. " + EVIDENCE_RULE)

VERIFIER_SYSTEM = ("You audit a label another annotator gave a bug report, using this codebook:\n\n" + CODEBOOK_TEXT +
                   "\nFirst build the strongest case that the label is wrong, checking the code with the tools when "
                   "available. Then decide. Agree only if the case against fails. " + EVIDENCE_RULE)

PROMPT_HASH = hashlib.sha256((TRIAGE_SYSTEM + CLASSIFIER_SYSTEM + VERIFIER_SYSTEM).encode()).hexdigest()[:12]


def run_meta() -> dict:
    """Recorded on every output row: which model played each role, and the prompt fingerprint."""
    return {"triage_model": llm.describe("triage"), "classifier_model": llm.describe("classifier"),
            "verifier_model": llm.describe("verifier"), "prompt_hash": PROMPT_HASH,
            "codebook_version": CODEBOOK["version"]}


def issue_prompt(rec: dict) -> str:
    return f"Repository: {rec['repo']}\nIssue: #{rec['number']} ({rec['url']})\n\n{rec['thread']}"


def triage(rec: dict) -> Triage:
    out, _ = llm.run_agent("triage", TRIAGE_SYSTEM, issue_prompt(rec), Triage, use_tools=False)
    return out


def classify(rec: dict):
    return llm.run_agent("classifier", CLASSIFIER_SYSTEM, issue_prompt(rec), Label)


def verify(rec: dict, label: Label):
    user = issue_prompt(rec) + "\n\n=== Label to audit ===\n" + json.dumps(label.model_dump(), indent=2)
    return llm.run_agent("verifier", VERIFIER_SYSTEM, user, Verification)
