# bug-study-agent

Fetch issues from PyO3-dependent crates, then triage, classify and cross-check them with two LLM agents.
Every disagreement goes to a human.

## Pipeline

| Step | File | What it does |
|---|---|---|
| 1 | `fetch.py` | Deterministic: crate → GitHub repo (crates.io), keyword issue search, full threads |
| 2 | `agents.triage` | Real free-threading bug or noise? Small model, no tools |
| 3 | `agents.classify` | Applies `src/bug_study_agent/codebook.yaml`; opens linked PRs, diffs and source via tools |
| 4 | `agents.verify` | Independent audit that argues against the label first |
| 5 | `run.py` | Orchestrates, routes `needs_human`, draws a fixed 15% audit sample of agreed items |
| 6 | `evaluate.py` | Agent–agent kappa, confusion matrix, agent–human kappa, precision on agreed items |

All outputs are schema-validated (`schemas.py`) and each label must include verbatim evidence quotes.

## Setup

```
uv sync                     # creates .venv from pyproject.toml / uv.lock
gh auth login                 # read-only token is enough
export ANTHROPIC_API_KEY=...
```

## Run

```
uv run bug-study-fetch risky_crates.csv candidates.jsonl
uv run bug-study-label candidates.jsonl labels.jsonl        # resumable
uv run bug-study-evaluate labels.jsonl human_calibration.csv
```

`risky_crates.csv` is the pilot's `pyo3_extension_modules_ft_status.csv` filtered to `risk_any == True`.

## Choosing models (custom LLMs)

Each role (triage, classifier, verifier) can use a different model, set in `src/bug_study_agent/llm_config.yaml` or the GUI's **Settings** tab:

- `anthropic`: the Claude API.
- `openai_compatible`: any OpenAI-style `/chat/completions` endpoint, e.g. OpenAI, OpenRouter, or a local Ollama, vLLM or LM Studio server. Set `base_url` and `model`.
- Keys stay out of the config: put them in your shell environment or in `.env` in the tool folder (copy `.env.example`; git ignores `.env`). The config stores only the variable's name (`api_key_env`). Edits to `.env` take effect without a restart.
- `structured`: `json_schema` if the server enforces schemas, `json_object` for JSON mode, `prompt` for models with neither. Output is always validated against the schema, with up to two automatic re-asks.
- `tools: false` for models without tool calling (the agent then sees only the issue thread).
- The **Test** button checks a role end to end. Every output row records `provider:model@endpoint` for each role.

For the paper, put the verifier on a different model family from the classifier.

## Web GUI

```
uv run bug-study-app            # then open http://127.0.0.1:8765 (localhost only)
```

- **Dashboard**: agent–agent, human–human and agent–human kappa, audit precision, confusion matrix, pending work, frozen run settings.
- **Review**: queues for *needs adjudication*, *audit sample*, *calibration (blind)* and *errors*. Calibration hides all agent output so human labels stay independent. Each coder enters a name; labels go to `adjudications.jsonl`. Two coders disagreeing on an item mark it as a conflict.
- **Run**: start or stop `fetch.py` and `run.py` and watch the log.
- **Export**: `human.csv` (calibration labels first, conflicts left out) for `evaluate.py`.

## Research protocol (fix before the full run)

1. Two humans label a 150–200 item calibration set; report their kappa.
2. Freeze models, prompts (`PROMPT_HASH`), and `src/bug_study_agent/codebook.yaml` version; every output row records them.
3. For the paper, set the verifier to a different model family in `src/bug_study_agent/llm_config.yaml` so the two coders' errors are less correlated.
4. Humans adjudicate every `needs_human` item and the audit sample; report precision on the audit sample.
5. Keep `src/bug_study_agent/codebook.yaml` private while the taxonomy is unpublished.

## Notes

- GitHub search allows about 30 requests a minute; `fetch.py` sleeps accordingly.
- Tool outputs are truncated at 20,000 characters to bound cost.
- `MAX_TURNS` caps each agent at 12 tool rounds; failures are logged as `status: error` for manual review.

## Layout

```
pyproject.toml, uv.lock      # uv project (src layout, hatchling build)
src/bug_study_agent/         # package: agents, llm, fetch, run, evaluate, app, schemas, codebook.yaml, llm_config.yaml, static/
.env, *.jsonl, *.csv         # your data and keys stay in the project folder (run commands from here)
```
