"""Optional AI layer. Off by default; Memodr works fully without it.

- enrich(): finds implicit structure the rules miss ("I told Sam I'd look at it" → a loop)
- answer(): writes a summarised answer to "ask" questions, citing source entries as [#id]

Providers:
  claude       Anthropic's Claude (pip install anthropic; `ant auth login` or ANTHROPIC_API_KEY)
  openai       OpenAI (OPENAI_API_KEY)
  gemini       Google Gemini, through its OpenAI-compatible endpoint (GEMINI_API_KEY)
  openrouter   OpenRouter: many models behind one key (OPENROUTER_API_KEY)
  ollama       a model running on this computer in Ollama: nothing leaves your computer
  lmstudio     a model running on this computer in LM Studio's server: nothing leaves your computer
  a URL        any other OpenAI-compatible server (http://host:port/v1)

Everything but Claude speaks the OpenAI chat-completions protocol, with the standard library only.
Choose one with `memodr serve --llm PROVIDER [--model NAME]`, or in ai-settings.txt (see
ai-settings.example.txt). Every capture becomes one request while this is on, so it's opt-in.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

CLAUDE_MODEL = os.environ.get("MEMODR_MODEL", "claude-opus-5-5")

# name: (base URL, environment variable holding the key, runs on this computer)
SERVICES = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", False),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", False),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", False),
    "ollama": ("http://localhost:11434/v1", None, True),
    "lmstudio": ("http://localhost:1234/v1", None, True),
}
LABELS = {"claude": "Claude", "openai": "OpenAI", "gemini": "Gemini", "openrouter": "OpenRouter",
          "ollama": "Ollama", "lmstudio": "LM Studio"}
ALIASES = {"anthropic": "claude", "lm-studio": "lmstudio", "lm_studio": "lmstudio", "google": "gemini"}
SETTINGS = Path(__file__).resolve().parent.parent / "ai-settings.txt"

ENRICH_SYSTEM = """You read one entry from a person's private second brain (a journal they write in quickly, from any device) and pull out the structure that simple keyword rules would miss.

Extract only what is clearly present:
- loops: commitments the writer has made to do something, phrased as a short imperative ("Send Sam the deck"). Not wishes, not other people's tasks.
- predictions: forecasts the writer makes about the future, with their probability (0.01 to 0.99). If they give no number, infer one from their wording ("probably" ≈ 0.7, "might" ≈ 0.4). Skip it if it isn't a real forecast.
- people: first names of people mentioned, lowercase, no @.
- tags: 1 to 4 short topical tags, lowercase, a single word or hyphenated.
- summary: what the entry is about, in at most 15 words.

Resolve relative dates against the date given and write them as YYYY-MM-DD. Use an empty string for a loop with no date. A prediction always needs resolve_by; if none is implied, use 90 days after the given date. Return empty arrays when nothing applies. Never invent commitments or forecasts the writer didn't make."""

ENRICH_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "people": {"type": "array", "items": {"type": "string"}},
        "loops": {"type": "array", "items": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "due_at": {"type": "string"}},
            "required": ["text", "due_at"], "additionalProperties": False}},
        "predictions": {"type": "array", "items": {
            "type": "object",
            "properties": {"claim": {"type": "string"}, "probability": {"type": "number"},
                           "resolve_by": {"type": "string"}},
            "required": ["claim", "probability", "resolve_by"], "additionalProperties": False}},
    },
    "required": ["summary", "tags", "people", "loops", "predictions"],
    "additionalProperties": False,
}

ASK_SYSTEM = """You are the recall layer of the user's second brain. You answer their questions about their own past using only the journal entries provided.

- Cite the entries that support each claim inline as [#id].
- If the entries don't answer the question, say so plainly. Never fill gaps with guesses: a second brain that invents memories is worse than none.
- Address the user as "you" ("you wrote…", "back in March you thought…").
- When the entries show their thinking changing over time, point that out; it's often the most useful part.
- Keep it short: under 150 words unless the question needs more. Plain prose, no headings."""


def _valid_date(s: str) -> str | None:
    try:
        return date.fromisoformat(s[:10]).isoformat()
    except (TypeError, ValueError):
        return None


def clean_enrich(data: dict, now: datetime) -> dict:
    """Whatever a model sent back, made safe to store: bounded, lowercased, real dates."""
    fallback_due = (now.date() + timedelta(days=90)).isoformat()
    items = lambda k: [x for x in (data.get(k) or []) if isinstance(x, dict)]
    words = lambda k: [str(x) for x in (data.get(k) or []) if isinstance(x, (str, int))]
    out = {
        "summary": str(data.get("summary") or "")[:200],
        "tags": [t.strip("#").lower() for t in words("tags") if t.strip("#")][:4],
        "people": [p.strip("@").lower() for p in words("people") if p.strip("@")][:8],
        "loops": [{"text": str(l["text"]).strip(), "due_at": _valid_date(str(l.get("due_at") or ""))}
                  for l in items("loops") if str(l.get("text") or "").strip()],
        "predictions": [],
    }
    for p in items("predictions"):
        if not str(p.get("claim") or "").strip():
            continue
        try:
            prob = float(p.get("probability", 0.7))
        except (TypeError, ValueError):
            prob = 0.7
        prob = prob / 100 if prob > 1 else prob  # "70" means 70%
        out["predictions"].append({"claim": str(p["claim"]).strip(), "probability": min(max(prob, 0.01), 0.99),
                                   "resolve_by": _valid_date(str(p.get("resolve_by") or "")) or fallback_due})
    return out


def _json_from(text: str) -> dict:
    """The JSON object in a model's reply, even wrapped in ```json fences or after <think>…</think>."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
    try:
        return json.loads(text)
    except ValueError:
        a, b = text.find("{"), text.rfind("}")
        if a >= 0 and b > a:
            return json.loads(text[a:b + 1])
        raise ValueError("the model didn't reply with JSON")


def _entries_block(sources: list[dict]) -> str:
    return "\n".join(f"[#{e['id']}] {e['created_at'][:16].replace('T', ' ')} ({e['ago']}): {e['text']}" for e in sources)


class Claude:
    """Anthropic's Claude, through the official SDK."""
    local = False
    origin = "claude"

    def __init__(self, model: str | None = None):
        import anthropic  # imported lazily so the rest of Memodr has no dependencies

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model or CLAUDE_MODEL
        self.name = f"Claude ({self.model})"
        self.where = "your notes go to Anthropic"

    def _create(self, **kwargs):
        # Server-side fallback: if the model declines, the API retries on a fallback model in the same call.
        resp = self.client.beta.messages.create(
            model=self.model,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            **kwargs,
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("Claude declined this request")
        return resp

    def enrich(self, text: str, now: datetime) -> dict:
        resp = self._create(
            max_tokens=16000,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": ENRICH_SCHEMA}},
            system=ENRICH_SYSTEM,
            messages=[{"role": "user", "content": f"Date: {now:%A %Y-%m-%d}\n\n<entry>\n{text}\n</entry>"}],
        )
        return clean_enrich(json.loads(next(b.text for b in resp.content if b.type == "text")), now)

    def answer(self, question: str, sources: list[dict], now: datetime, period_label: str | None = None) -> str:
        entries = "\n".join(f"[#{e['id']}] {e['created_at'][:16].replace('T', ' ')} ({e['ago']}): {e['text']}"
                            for e in sources)
        scope = f"The entries below are from {period_label}.\n" if period_label else ""
        resp = self._create(
            max_tokens=16000,
            output_config={"effort": "medium"},
            system=ASK_SYSTEM,
            messages=[{"role": "user", "content": f"Today is {now:%A %Y-%m-%d}. {scope}\n<entries>\n{entries}\n</entries>\n\n"
                                                  f"Question: {question}"}],
        )
        return "".join(b.text for b in resp.content if b.type == "text").strip()


class OpenAICompatible:
    """Any server that speaks OpenAI's chat-completions protocol: OpenAI, Gemini, OpenRouter, Ollama, LM Studio…"""
    origin = "ai"

    def __init__(self, provider: str, base_url: str, key: str | None, model: str | None, local: bool, timeout: int = 180):
        self.base, self.key, self.local, self.timeout = base_url.rstrip("/"), key, local, timeout
        self.model = model or self._first_model(provider)
        self.name = f"{LABELS.get(provider, base_url)} ({self.model})"
        self.where = "on this computer: nothing leaves it" if local else f"your notes go to {LABELS.get(provider, base_url)}"
        self._format = "json_schema"  # what this server accepts for structured replies, learned on the first try

    def _post(self, path: str, body: dict | None = None) -> dict:
        headers = {"Content-Type": "application/json", "User-Agent": "memodr"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers=headers, method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"{e.code} from {self.base}: {detail}") from None

    def _first_model(self, provider: str) -> str:
        if not self.local:
            raise ValueError(f"name a model for {LABELS.get(provider, provider)} with --model (or model= in ai-settings.txt)")
        try:
            models = self._loaded(provider) or [m["id"] for m in self._post("/models").get("data", [])
                                                if "embed" not in m["id"].lower()]
        except OSError:
            raise ValueError(f"{LABELS.get(provider, 'Nothing')} isn't answering at {self.base}. Is it running, with its server on?"
                             if provider in LABELS else f"Nothing is answering at {self.base}.") from None
        if not models:
            raise ValueError(f"{LABELS.get(provider, provider)} has no model loaded. Load or pull one first.")
        return models[0]

    def _loaded(self, provider: str) -> list[str]:
        """The models already in memory, so Memodr doesn't make LM Studio or Ollama load a different one."""
        root = self.base[:-3] if self.base.endswith("/v1") else self.base
        try:
            if provider == "lmstudio":
                d = json.loads(urllib.request.urlopen(root + "/api/v0/models", timeout=5).read())
                return [m["id"] for m in d.get("data", []) if m.get("state") == "loaded" and m.get("type") in ("llm", "vlm")]
            if provider == "ollama":
                d = json.loads(urllib.request.urlopen(root + "/api/ps", timeout=5).read())
                return [m["name"] for m in d.get("models", []) if "embed" not in m["name"].lower()]
        except (OSError, ValueError):
            pass
        return []

    def _chat(self, system: str, user: str, schema: dict | None = None) -> str:
        body = {"model": self.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": 0.2}
        if schema is not None:
            formats = ["json_schema", "json_object", None]
            for fmt in formats[formats.index(self._format):]:
                b = dict(body)
                if fmt == "json_schema":
                    b["response_format"] = {"type": "json_schema", "json_schema": {"name": "entry", "schema": schema, "strict": True}}
                elif fmt == "json_object":
                    b["response_format"] = {"type": "json_object"}
                if fmt != "json_schema":  # without a schema the server can enforce, describe it
                    b["messages"] = [{"role": "system", "content": system + "\n\nReply with one JSON object only, matching this "
                                      "JSON Schema:\n" + json.dumps(schema)}, body["messages"][1]]
                try:
                    reply = self._post("/chat/completions", b)
                    self._format = fmt
                    break
                except RuntimeError as e:
                    if not str(e).startswith("400") or fmt is None:
                        raise
        else:
            reply = self._post("/chat/completions", body)
        choice = (reply.get("choices") or [{}])[0]
        return (choice.get("message") or {}).get("content") or ""

    def enrich(self, text: str, now: datetime) -> dict:
        raw = self._chat(ENRICH_SYSTEM, f"Date: {now:%A %Y-%m-%d}\n\n<entry>\n{text}\n</entry>", schema=ENRICH_SCHEMA)
        return clean_enrich(_json_from(raw), now)

    def answer(self, question: str, sources: list[dict], now: datetime, period_label: str | None = None) -> str:
        scope = f"The entries below are from {period_label}.\n" if period_label else ""
        raw = self._chat(ASK_SYSTEM, f"Today is {now:%A %Y-%m-%d}. {scope}\n<entries>\n{_entries_block(sources)}\n</entries>\n\n"
                                     f"Question: {question}")
        text = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
        if not text:  # small reasoning models sometimes think and then say nothing
            raise RuntimeError("the model gave no answer")
        return text


def read_settings(path: Path | None = None) -> dict:
    """ai-settings.txt: lines of key = value (provider, model, url, key). # starts a comment."""
    path = path or SETTINGS
    out = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            k, eq, v = line.partition("=")
            if eq and k.strip() and v.strip():
                out[k.strip().lower()] = v.strip()
    return out


def make_llm(enabled, model: str | None = None, url: str | None = None, key: str | None = None):
    """Start the chosen AI layer, or return None with a printed reason (Memodr carries on without it).
    `enabled`: False/None (off unless ai-settings.txt or MEMODR_LLM names a provider), True (that, else Claude),
    or a provider name or URL."""
    s = read_settings()
    if enabled in (None, False):
        enabled = os.environ.get("MEMODR_LLM") or s.get("provider")
        if not enabled:
            return None
    provider = (os.environ.get("MEMODR_LLM") or s.get("provider") or "claude") if enabled is True else str(enabled)
    provider = ALIASES.get(provider.strip().lower(), provider.strip().lower()) if not provider.startswith("http") else provider.strip()
    model = model or os.environ.get("MEMODR_MODEL") or s.get("model")
    try:
        if provider == "claude":
            return Claude(model)
        if provider.startswith(("http://", "https://")):
            local = bool(re.match(r"https?://(localhost|127\.0\.0\.1|\[::1\])[:/]", provider))
            return OpenAICompatible(provider, provider, key or os.environ.get("MEMODR_LLM_KEY") or s.get("key"), model, local)
        if provider not in SERVICES:
            raise ValueError(f"unknown provider {provider}: use claude, {', '.join(SERVICES)}, or a URL")
        base, env, local = SERVICES[provider]
        base = url or os.environ.get("MEMODR_LLM_URL") or s.get("url") or base
        k = key or os.environ.get("MEMODR_LLM_KEY") or s.get("key") or (os.environ.get(env) if env else None)
        if env and not k:
            raise ValueError(f"{LABELS[provider]} needs a key: set {env}, or key= in ai-settings.txt")
        return OpenAICompatible(provider, base, k, model, local)
    except ImportError:
        print("  ! Claude needs the Anthropic SDK: pip install anthropic   (continuing without AI)")
    except ValueError as e:
        print(f"  ! {e}   (continuing without AI)")
    except Exception as e:
        hint = " Run `ant auth login` or set ANTHROPIC_API_KEY." if provider == "claude" else ""
        print(f"  ! Couldn't start {LABELS.get(provider, provider)} ({e}).{hint} Continuing without AI.")
    return None
