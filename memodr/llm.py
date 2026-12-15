"""Optional Claude layer. Off by default (`memodr serve --llm` turns it on).

- enrich(): finds implicit structure the rules miss ("I told Sam I'd look at it" → a loop)
- answer(): writes a summarised answer to "ask" questions, citing source entries as [#id]

Needs `pip install anthropic` and credentials (`ant auth login`, or ANTHROPIC_API_KEY).
Every capture becomes one API call while this is on, so it's opt-in.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta

MODEL = os.environ.get("MEMODR_MODEL", "claude-opus-5-5")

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


class Claude:
    def __init__(self, model: str = MODEL):
        import anthropic  # imported lazily so the rest of Memodr has no dependencies

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model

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
        raw = next(b.text for b in resp.content if b.type == "text")
        data = json.loads(raw)
        fallback_due = (now.date() + timedelta(days=90)).isoformat()
        return {
            "summary": str(data.get("summary", ""))[:200],
            "tags": [t.strip("#").lower() for t in data.get("tags", []) if t.strip("#")][:4],
            "people": [p.strip("@").lower() for p in data.get("people", []) if p.strip("@")][:8],
            "loops": [{"text": l["text"].strip(), "due_at": _valid_date(l.get("due_at", ""))}
                      for l in data.get("loops", []) if l.get("text", "").strip()],
            "predictions": [{"claim": p["claim"].strip(),
                             "probability": min(max(float(p.get("probability", 0.7)), 0.01), 0.99),
                             "resolve_by": _valid_date(p.get("resolve_by", "")) or fallback_due}
                            for p in data.get("predictions", []) if p.get("claim", "").strip()],
        }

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


def make_llm(enabled: bool):
    """Return a Claude instance, or None with a printed reason."""
    if not enabled:
        return None
    try:
        return Claude()
    except ImportError:
        print("  ! --llm needs the Anthropic SDK: pip install anthropic   (continuing without Claude)")
    except Exception as e:
        print(f"  ! Couldn't start Claude ({e}). Run `ant auth login` or set ANTHROPIC_API_KEY. Continuing without it.")
    return None
