"""Turn a raw capture into structure, using rules only (no network, no LLM).

Recognised syntax, all case-insensitive, any line or sentence:

  #tag  @person
  todo: … / need to … / remember to … / I'll … [by friday | tomorrow | in 3 days | on 2026-12-20]
  predict: … 70% by june            (also: bet:, forecast:, "I predict …")
  future me: …                      (also: capsule:, "future me in 6 months: …", "remind me in 3 months: …")
  decided: …                        (schedules a 90-day decision review)

The LLM enricher (llm.py) can add implicit items on top of these; rules stay the
predictable baseline.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WEEKDAY_ABBR = {d[:3]: i for i, d in enumerate(WEEKDAYS)}
MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]
MONTH_ABBR = {m[:3]: i + 1 for i, m in enumerate(MONTHS)}

def dfmt(d, fmt: str) -> str:
    """strftime with %-d (day without a leading zero) on every system: Windows has no %-d."""
    return d.strftime(fmt.replace("%-d", str(d.day)))


TAG_RE = re.compile(r"(?<![\w&])#([A-Za-z][\w-]*)")
PERSON_RE = re.compile(r"(?<![\w.])@([A-Za-z][\w-]*)")
URL_RE = re.compile(r"https?://\S+")

LOOP_RE = re.compile(
    r"^(?:[-*•]\s*)?(?:"
    r"(?P<soft>i'?ll\s+|i\s+will\s+)|"
    r"\[\s?\]\s*|todo\b[:\s]*|to-?do\b[:\s]*|"
    r"(?:i\s+)?(?:need|have|ought)\s+to\s+|(?:i\s+)?(?:must|should)\s+|"
    r"remember\s+to\s+|remind\s+me\s+to\s+|don'?t\s+forget\s+(?:to\s+)?|"
    r"(?:i\s+)?promised?\s+(?:to\s+)?"
    r")(?P<body>.+)$",
    re.I,
)
PREDICT_RE = re.compile(r"^(?:[-*•]\s*)?(?:predict(?:ion)?|bet|forecast)\s*[:\-]\s*(?P<body>.+)$", re.I)
PREDICT_INLINE_RE = re.compile(r"\bi\s+(?:predict|bet|forecast)\s+(?:that\s+)?(?P<body>.+)$", re.I)
CAPSULE_RE = re.compile(
    r"^(?:[-*•]\s*)?(?:dear\s+)?(?:future\s+me|capsule|note\s+to\s+future\s+(?:me|self)|remind\s+me)"
    r"(?P<when>\s+(?:in|on|at)\s+[^:,]+?)?\s*(?::|,|\s-\s)\s*(?P<body>.+)$",
    re.I | re.S,
)
DECISION_RE = re.compile(r"^(?:[-*•]\s*)?(?:decided|decision)\s*[:\-]\s*(?P<body>.+)$", re.I | re.S)
PROB_RE = re.compile(r"\(?\b(\d{1,3})\s?%\)?")


# ── dates ──────────────────────────────────────────────────────────────────

def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    last = [31, 29 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 28,
            31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, last))


def _month_index(word: str) -> int | None:
    w = word.lower().rstrip(".")
    if w in MONTHS:
        return MONTHS.index(w) + 1
    if w == "sept":
        return 9
    return MONTH_ABBR.get(w) if len(w) == 3 else None


def _weekday_date(today: date, idx: int, next_week: bool = False) -> date:
    """'friday' → the coming Friday (today if it is Friday); 'next friday' → Friday of next week."""
    if next_week:
        return today + timedelta(days=7 - today.weekday() + idx)
    return today + timedelta(days=(idx - today.weekday()) % 7)


def find_date(text: str, today: date) -> tuple[date | None, str | None]:
    """Return (date, matched_phrase) for the first date expression in text."""
    t = text.lower()

    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])), m[0]
        except ValueError:
            pass

    m = re.search(r"\b(today|tonight|eod)\b", t)
    if m:
        return today, m[0]
    m = re.search(r"\btomorrow\b", t)
    if m:
        return today + timedelta(days=1), m[0]

    m = re.search(r"\bin\s+(a|an|one|two|three|four|five|six|\d+)\s+(day|week|month|year)s?\b", t)
    if m:
        words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
        n = int(m[1]) if m[1].isdigit() else words[m[1]]
        unit = m[2]
        if unit == "day":
            return today + timedelta(days=n), m[0]
        if unit == "week":
            return today + timedelta(weeks=n), m[0]
        if unit == "month":
            return _add_months(today, n), m[0]
        return _add_months(today, 12 * n), m[0]

    m = re.search(r"\b(?:by\s+)?(?:the\s+)?end\s+of\s+(?:the\s+)?(week|month|year)\b|\b(eow|eom|eoy)\b", t)
    if m:
        unit = m[1] or {"eow": "week", "eom": "month", "eoy": "year"}[m[2]]
        if unit == "week":
            return today + timedelta(days=(4 - today.weekday()) % 7), m[0]
        if unit == "month":
            return _add_months(today.replace(day=1), 1) - timedelta(days=1), m[0]
        return date(today.year, 12, 31), m[0]

    m = re.search(r"\bnext\s+week\b", t)
    if m:
        return today + timedelta(days=7 - today.weekday()), m[0]
    m = re.search(r"\b(?:this\s+)?weekend\b", t)
    if m:
        return today + timedelta(days=(5 - today.weekday()) % 7), m[0]
    m = re.search(r"\bnext\s+(month|year)\b", t)
    if m:
        if m[1] == "month":
            return _add_months(today.replace(day=1), 1), m[0]
        return date(today.year + 1, 1, 1), m[0]

    m = re.search(r"\b(?:(next|this|by|on|before|until)\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", t)
    if not m:
        m = re.search(r"\b(next|by|on|before|until)\s+(mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\b", t)
    if m:
        return _weekday_date(today, WEEKDAY_ABBR[m[2][:3]], next_week=(m[1] == "next")), m[0].strip()

    # "dec 20", "20 dec", "december 2027", "june"
    for pattern, day_g, mon_g in ((r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3,9})\.?(?:\s+(\d{4}))?\b", 1, 2),
                                  (r"\b([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b", 2, 1)):
        for m in re.finditer(pattern, t):
            mi = _month_index(m[mon_g])
            if not mi:
                continue
            y = int(m[3]) if m[3] else today.year
            try:
                d = date(y, mi, int(m[day_g]))
            except ValueError:
                continue
            if not m[3] and d < today:
                d = d.replace(year=y + 1)
            return d, m[0]
    for m in re.finditer(r"\b(?:by\s+(?:the\s+)?end\s+of|end\s+of|by|in|before)\s+([a-z]{3,9})(?:\s+(\d{4}))?\b", t):
        mi = _month_index(m[1])
        if not mi:
            continue
        y = int(m[2]) if m[2] else (today.year if mi >= today.month else today.year + 1)
        return _add_months(date(y, mi, 1), 1) - timedelta(days=1), m[0]
    m = re.search(r"\b(?:by|in|before|end\s+of)\s+(\d{4})\b", t)
    if m:
        return date(int(m[1]), 12, 31), m[0]
    return None, None


# ── extraction ─────────────────────────────────────────────────────────────

def _sentences(text: str) -> list[str]:
    out: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # Split on sentence ends that are followed by a capital or a list marker.
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\[\-*•])", line)
        out.extend(p.strip() for p in parts if p.strip())
    return out


def _clean(s: str) -> str:
    s = s.strip().rstrip(".").strip()
    return s[:1].upper() + s[1:] if s else s


def parse(text: str, now: datetime | None = None) -> dict:
    """Extract structure from a capture. Pure function; safe to call anywhere."""
    now = now or datetime.now()
    today = now.date()
    result: dict = {
        "kind": "note",
        "tags": sorted({t.lower() for t in TAG_RE.findall(text)}),
        "people": sorted({p.lower() for p in PERSON_RE.findall(text)}),
        "loops": [],
        "predictions": [],
        "capsules": [],
        "keep": False,
    }
    stripped = text.replace("\u2019", "'").strip()
    if "keep" in result["tags"] or "star" in result["tags"]:
        result["keep"] = True

    urls = URL_RE.findall(stripped)
    if urls and len(URL_RE.sub("", stripped).strip()) < 80:
        result["kind"] = "link"

    # Whole-entry forms first: capsule and decision take the full text.
    m = CAPSULE_RE.match(stripped)
    if m:
        when = (m["when"] or "").strip()
        d, _ = find_date(when, today) if when else (None, None)
        result["kind"] = "capsule"
        result["capsules"].append({
            "text": _clean(m["body"]),
            "deliver_at": (d or _add_months(today, 6)).isoformat(),
        })
        return result

    m = DECISION_RE.match(stripped)
    if m:
        body = _clean(m["body"])
        result["kind"] = "decision"
        result["capsules"].append({
            "text": f"Decision review: {body}\n\nWith 90 days of hindsight, was this the right call? What did you learn?",
            "deliver_at": (today + timedelta(days=90)).isoformat(),
            "is_review": True,
        })
        return result

    for s in _sentences(stripped):
        pm = PREDICT_RE.match(s) or PREDICT_INLINE_RE.search(s)
        if pm:
            body = pm["body"]
            probs = list(PROB_RE.finditer(body))  # the last percentage is the confidence
            prob_m = probs[-1] if probs else None
            prob = min(max(int(prob_m[1]), 1), 99) / 100 if prob_m else 0.7
            claim = body[:prob_m.start()] + body[prob_m.end():] if prob_m else body
            d, _ = find_date(body, today)
            result["predictions"].append({
                "claim": _clean(re.sub(r"\s*,\s*(?=#|$)", " ", re.sub(r"\s{2,}", " ", claim))).rstrip(", "),
                "probability": prob,
                "resolve_by": (d or today + timedelta(days=90)).isoformat(),
            })
            if result["kind"] == "note":
                result["kind"] = "prediction"
            continue

        lm = LOOP_RE.match(s)
        if lm:
            body = lm["body"]
            d, _ = find_date(body, today)
            if lm["soft"] and not d:
                continue
            result["loops"].append({
                "text": _clean(body),
                "due_at": d.isoformat() if d else None,
            })
    return result


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(parse(" ".join(sys.argv[1:]) or sys.stdin.read()), indent=2))
