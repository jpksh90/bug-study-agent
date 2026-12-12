"""Provider-neutral agent loop: tool use + a schema-validated final answer.

Backends: Anthropic (Claude API) and any OpenAI-compatible /chat/completions endpoint
(OpenAI, OpenRouter, Ollama, vLLM, LM Studio, ...). Configured per role in llm_config.yaml.
"""
import copy
import json
import os
import urllib.error
import urllib.request

import yaml
from pydantic import ValidationError

from bug_study_agent.gh_tools import DISPATCH, TOOLS

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "llm_config.yaml")
MAX_TURNS = 12
MAX_FIX_ATTEMPTS = 2  # re-asks when a model returns JSON that fails validation
ROLES = ("triage", "classifier", "verifier")


DOTENV_PATH = os.path.join(os.getcwd(), ".env")


def env_value(name: str) -> str:
    """A key from the process environment, else from the tool folder's .env file (re-read on every call,
    so edits take effect without a restart)."""
    if not name:
        return ""
    if os.environ.get(name):
        return os.environ[name]
    if os.path.exists(DOTENV_PATH):
        for line in open(DOTENV_PATH, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip().removeprefix("export ").strip() == name:
                return v.strip().strip('"').strip("'")
    return ""


def key_source(name: str) -> str:
    if not name:
        return "not needed"
    if os.environ.get(name):
        return "set (environment)"
    return "set (.env)" if env_value(name) else "missing"


def load_config() -> dict:
    return yaml.safe_load(open(CONFIG_PATH))


def role_config(role: str) -> dict:
    cfg = load_config()["roles"][role]
    cfg.setdefault("structured", "json_schema")
    cfg.setdefault("tools", True)
    cfg.setdefault("base_url", "")
    cfg.setdefault("api_key_env", "")
    return cfg


def describe(role: str) -> str:
    c = role_config(role)
    where = c["base_url"] or ("api.anthropic.com" if c["provider"] == "anthropic" else "")
    return f"{c['provider']}:{c['model']}@{where}"


def _run_tool(name: str, args: dict) -> str:
    fn = DISPATCH.get(name)
    if not fn:
        return f"ERROR: unknown tool {name}"
    try:
        return fn(**args)
    except Exception as e:  # tool errors go back to the model
        return f"ERROR: {e!r}"[:500]


# ---------------------------------------------------------------- Anthropic
def _anthropic(cfg, system, user, schema, use_tools, calls):
    import anthropic

    key = env_value(cfg["api_key_env"]) or None
    client = anthropic.Anthropic(api_key=key, base_url=cfg["base_url"] or None)
    messages = [{"role": "user", "content": user}]
    for _ in range(MAX_TURNS):
        kw = dict(model=cfg["model"], max_tokens=4096, system=system, messages=messages, output_format=schema)
        if use_tools:
            kw["tools"] = TOOLS
        resp = client.messages.parse(**kw)
        if resp.stop_reason != "tool_use":
            return resp.parsed_output
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for b in resp.content:
            if b.type == "tool_use":
                calls.append({"tool": b.name, "input": b.input})
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": _run_tool(b.name, b.input)})
        messages.append({"role": "user", "content": results})
    raise RuntimeError("agent exceeded MAX_TURNS without answering")


# ---------------------------------------------------------- OpenAI-compatible
_UNSUPPORTED = ("minItems", "maxItems", "minLength", "maxLength", "format", "default", "title")


def _strict_schema(schema_cls) -> dict:
    """JSON schema in the strict subset most OpenAI-style servers accept. Pydantic still validates fully."""
    s = copy.deepcopy(schema_cls.model_json_schema())

    def walk(node):
        if isinstance(node, dict):
            for k in _UNSUPPORTED:
                node.pop(k, None)
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(s)
    return s


def _post(cfg, payload) -> dict:
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    key = env_value(cfg["api_key_env"])
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        return json.load(urllib.request.urlopen(req, timeout=300))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} from {url}: {e.read().decode(errors='ignore')[:500]}") from None


def _openai(cfg, system, user, schema, use_tools, calls):
    if not cfg["base_url"]:
        raise RuntimeError("openai_compatible provider needs base_url")
    strict = _strict_schema(schema)
    mode = cfg["structured"]
    sys_text = system
    if mode in ("json_object", "prompt"):
        sys_text += ("\n\nWhen you give your final answer, reply with ONLY a JSON object matching this JSON schema, "
                     "no prose and no code fences:\n" + json.dumps(strict))
    messages = [{"role": "system", "content": sys_text}, {"role": "user", "content": user}]
    tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                               "parameters": t["input_schema"]}} for t in TOOLS]
    fixes = 0
    for _ in range(MAX_TURNS + MAX_FIX_ATTEMPTS):
        payload = {"model": cfg["model"], "messages": messages}
        if use_tools:
            payload["tools"] = tools
        if mode == "json_schema":
            payload["response_format"] = {"type": "json_schema",
                                          "json_schema": {"name": schema.__name__, "schema": strict, "strict": True}}
        elif mode == "json_object":
            payload["response_format"] = {"type": "json_object"}
        msg = _post(cfg, payload)["choices"][0]["message"]
        if msg.get("tool_calls"):
            messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": msg["tool_calls"]})
            for tc in msg["tool_calls"]:
                try:
                    args = json.loads(tc["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                calls.append({"tool": tc["function"]["name"], "input": args})
                messages.append({"role": "tool", "tool_call_id": tc["id"],
                                 "content": _run_tool(tc["function"]["name"], args)})
            continue
        text = (msg.get("content") or "").strip()
        if text.startswith("```"):
            text = text.strip("`").removeprefix("json").strip()
        try:
            return schema.model_validate_json(text)
        except ValidationError as e:
            if fixes >= MAX_FIX_ATTEMPTS:
                raise RuntimeError(f"invalid structured output after {fixes} retries: {e}") from None
            fixes += 1
            messages.append({"role": "assistant", "content": text})
            messages.append({"role": "user", "content": f"That JSON does not match the schema: {e}. "
                                                        "Reply again with only the corrected JSON object."})
    raise RuntimeError("agent exceeded MAX_TURNS without answering")


# ------------------------------------------------------------------- public
def run_agent(role: str, system: str, user: str, schema, use_tools: bool = True):
    """Returns (parsed_output, tool_calls). Tools are used only if the role's config allows them."""
    cfg = role_config(role)
    calls: list = []
    use_tools = use_tools and bool(cfg["tools"])
    backend = {"anthropic": _anthropic, "openai_compatible": _openai}.get(cfg["provider"])
    if not backend:
        raise RuntimeError(f"unknown provider {cfg['provider']!r} for role {role}")
    return backend(cfg, system, user, schema, use_tools, calls), calls


def test_role(role: str) -> str:
    """Tiny round trip used by the GUI's 'Test' button."""
    from pydantic import BaseModel

    class Ping(BaseModel):
        reply: str

    out, _ = run_agent(role, "You are a connectivity check.", 'Answer with reply = "pong".', Ping, use_tools=False)
    return out.reply
