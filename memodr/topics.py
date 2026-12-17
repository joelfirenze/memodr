"""What do I have on X? Everything in your brain on a topic, grouped by what it is, and ways to narrow it down
when there's a lot.

  "What do I have on systems thinking?"   "Anything about Asia?"   "Everything on China"

Offline, Memodr finds every entry that names the topic (in its title, its text or a #tag), says which are
*about* it and which only mention it, and, when there's a lot, offers narrower angles: the words that turn up
with the topic far more than elsewhere in your brain, plus kinds and years. With the AI layer on, a model also
writes a short overview of what you have, asks which angle you mean when the topic is broad, and suggests
related words to look for (China: Chinese, Beijing).

Topic words match the start of words, so "asia" finds Asian and Asia-Pacific; very short ones (AI, EU) match
whole words only. "a|b" looks for either; narrowing adds words that must also be there.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime

from .textsim import STOP

ASKS = [re.compile(p, re.I) for p in (
    r"^\s*(?:what|anything|which|how much)\b[^?]*?\b(?:have|got|kept|saved|read|written|wrote|collected|noted)\b[^?]*?"
    r"\b(?:on|about|regarding|re)\s+(.+?)\s*\??\s*$",
    r"^\s*(?:show me\s+|find\s+)?(?:everything|all|anything|what)\s+(?:(?:i|i've|i have|we have)\s+(?:got\s+)?)?"
    r"(?:on|about)\s+(.+?)\s*\??\s*$",
)]
BROAD = 25          # more than this many, and Memodr offers to narrow it down
PER_GROUP = 8       # shown in each group before "show all"
WORDS = re.compile(r"[a-z][a-z'-]{3,}")
GENERIC = set("""
also would could should might must shall many much more most less least well even just like said says year years
first last next new old good great little long high best part parts using used use uses based make makes made
book books read reading chapter chapters page pages opened bought finished kindle play author edition press
within without across around among upon onto into toward towards whether while there their them they these those
which where when what that this with from have been being were will about after before over under between
people world thing things time times often very really several various different important however although
because therefore thus hence including include includes example examples case cases number numbers level levels
report reports article articles note notes episode episodes chat chats entry entries link links http https www
united states international national global countries country region regions south north east west middle
issues issue greater take takes taken become becomes changes ways impact resources government public support
policy office shifts operating stakeholders agencies immediately user users dive production population trends
create creates created social political economic future futures today second third already another
""".split())


def subject_of(q: str) -> str | None:
    """The X in "what do I have on X?", or None when the question isn't that kind of question."""
    for rx in ASKS:
        m = rx.match(q or "")
        if m:
            s = re.sub(r"^(?:the|a|an|my)\s+", "", m.group(1).strip(" \"'“”‘’.!"), flags=re.I).strip()
            return s or None
    return None


def _pattern(term: str) -> re.Pattern | None:
    words = [re.escape(w) for w in re.split(r"[\s_-]+", term.strip().lstrip("#@").lower()) if w]
    if not words:
        return None
    tail = r"\b" if len(words) == 1 and len(words[0]) <= 3 else ""  # "ai" shouldn't find "aim"
    return re.compile(r"\b" + r"[\s_-]+".join(words) + tail, re.I)


def _slug(term: str) -> str:
    return re.sub(r"[\s_]+", "-", term.strip().lstrip("#@").lower())


def _title(brain, r, meta: dict) -> str | None:  # noqa: ARG001 (brain kept for symmetry)
    from .brain import DOCUMENT_KINDS
    return meta.get("title") if r["kind"] in DOCUMENT_KINDS else None


def _kind_key(kind: str) -> str:
    from .brain import DOCUMENT_KINDS
    return kind if kind in DOCUMENT_KINDS else "notes"


def _snippet(text: str, pats: list[re.Pattern], width: int = 90) -> str:
    for p in pats:
        m = p.search(text)
        if m:
            a, b = max(0, m.start() - width), min(len(text), m.end() + width)
            s = " ".join(text[a:b].split())
            return ("…" if a else "") + s + ("…" if b < len(text) else "")
    return " ".join(text[:2 * width].split()) + ("…" if len(text) > 2 * width else "")


def _hay(brain, r, title: str | None) -> str:
    return (title or "") + "\n" + brain._index_text(r)


def _candidates(brain, terms: list[str], now: datetime):
    """Rows that might hold any of the terms: a cheap SQL pass before the exact match."""
    likes, args = [], []
    for t in terms:
        first = re.split(r"[\s_-]+", t.strip().lstrip("#@"))[0]
        likes.append("(text LIKE ? OR meta LIKE ?)")
        args += [f"%{first}%", f"%{first}%"]
    tagged = defaultdict(set)
    slugs = [_slug(t) for t in terms]
    for r in brain._q(f"SELECT entry_id, tag FROM tags WHERE kind='tag' AND tag IN ({','.join('?' * len(slugs))})", slugs):
        tagged[r["entry_id"]].add(r["tag"])
    ids = ",".join(str(i) for i in tagged) or "0"
    rows = brain._q(f"SELECT * FROM entries WHERE kind != 'capsule' AND (({' OR '.join(likes)}) OR id IN ({ids}))", args)
    sealed = brain._sealed_ids(now.date())
    return [r for r in rows if r["id"] not in sealed], tagged


def _words(brain, r) -> set:
    meta = json.loads(r["meta"] or "{}")
    words = set(WORDS.findall(_hay(brain, r, _title(brain, r, meta))[:30000].lower()))
    return {w.strip("'-") for w in words} - STOP - GENERIC


def _doc_freq(brain) -> tuple[Counter, int]:
    """How many entries hold each word. Kept until entries change; new entries are added to it."""
    key = brain._index_key
    cache = getattr(brain, "_topic_df", None)
    if cache and cache[0] == key and key is not None:
        return cache[1], cache[2]
    sql = "SELECT id, kind, text, meta FROM entries WHERE kind != 'capsule'"
    old = cache[0] if cache else None
    if old and key and old[1] is not None and key[2] == old[2] and \
            key[0] - old[0] == brain._one("SELECT count(*) FROM entries WHERE id > ?", (old[1],))[0]:
        df, n, rows = cache[1], cache[2], brain._q(sql + " AND id > ?", (old[1],))
    else:
        df, n, rows = Counter(), 0, brain._q(sql)
    for r in rows:
        df.update(_words(brain, r))
        n += 1
    brain._topic_df = (key, df, n)
    return df, n


def _themes(brain, ids: list[int], exclude: list[str], k: int = 8) -> list[dict]:
    """Words that turn up with this topic far more often than in the rest of your brain."""
    brain.index()  # keeps _index_key current
    n = len(ids)
    if n < 6:
        return []
    df, n_all = _doc_freq(brain)
    local = Counter()
    for r in brain._q(f"SELECT id, kind, text, meta FROM entries WHERE id IN ({','.join(map(str, ids))})"):
        local.update(_words(brain, r))
    floor = max(3, math.ceil(0.04 * n))
    stems = {x[:4] for t in exclude for x in re.split(r"[\s_|-]+", t.lower().lstrip("#@")) if len(x) >= 4}
    skip = {x for t in exclude for x in re.split(r"[\s_|-]+", t.lower().lstrip("#@"))}
    scored = {}
    for w, c in local.items():
        if c < floor or len(w) < 4 or w in skip or w[:4] in stems:  # china: not "chinese" either
            continue
        share_all = df[w] / n_all
        if share_all > 0.3:
            continue
        lift = (c / n) / share_all
        if lift >= 2:  # distinctive, not just common: favour how much it stands out over how often it appears
            scored[w] = (math.sqrt(c) * math.log(lift) ** 1.5, c)
    for w in list(scored):  # "markets" and "market": keep one
        if w.endswith("s") and w[:-1] in scored:
            del scored[w]
    best = sorted(scored.items(), key=lambda x: -x[1][0])[:k]
    return [{"term": w, "n": c} for w, (_, c) in best]


def find(brain, subject: str, narrow: list[str] | None = None, kind: str | None = None, year: str | None = None,
         now: datetime | None = None, ai: bool = True) -> dict:
    now = now or datetime.now()
    terms = [t.strip() for t in (subject or "").split("|") if t.strip()]
    narrow = [t.strip() for t in (narrow or []) if t and t.strip()]
    pats = [p for p in map(_pattern, terms) if p]
    if not pats:
        raise ValueError("say what to look for")
    and_pats = [[p for p in map(_pattern, t.split("|")) if p] for t in narrow]  # each must match; "a|b" either
    labels = dict(brain.HISTORY_KINDS)
    with brain.lock:
        rows, tagged = _candidates(brain, terms, now)
        found = []
        for r in rows:
            meta = json.loads(r["meta"] or "{}")
            title = _title(brain, r, meta)
            hay = _hay(brain, r, title)
            n = sum(len(p.findall(hay)) for p in pats)
            is_tagged = r["id"] in tagged
            if not n and not is_tagged:
                continue
            if any(ps and not any(p.search(hay) for p in ps) for ps in and_pats):
                continue
            in_title = bool(title) and any(p.search(title) for p in pats)
            found.append({
                "id": r["id"], "kind": r["kind"], "group": _kind_key(r["kind"]), "day": r["created_at"][:10],
                "title": title or None, "excerpt": None if title else " ".join(r["text"].split())[:140],
                "snippet": _snippet(brain._index_text(r), pats), "n": n,
                "about": in_title or is_tagged or n >= 3 or (n >= 2 and len(hay) < 3000),
            })
        everything = found
        if kind:
            found = [f for f in found if f["group"] == kind]
        if year:
            found = [f for f in found if f["day"][:4] == str(year)]
        found.sort(key=lambda f: f["day"], reverse=True)  # newest first among equals
        found.sort(key=lambda f: (not f["about"], -min(f["n"], 20)))
        groups = defaultdict(list)
        for f in found:
            groups[f["group"]].append(f)
        order = sorted(groups, key=lambda g: -len(groups[g]))
        limit = 200 if kind else PER_GROUP
        out_groups = [{"kind": g, "label": labels.get(g, g.title()), "n": len(groups[g]),
                       "about": sum(f["about"] for f in groups[g]), "items": groups[g][:limit],
                       "more": max(0, len(groups[g]) - limit)} for g in order]
        total = len(found)
        kinds = Counter(f["group"] for f in everything if not year or f["day"][:4] == str(year))
        years = Counter(f["day"][:4] for f in everything if not kind or f["group"] == kind)
        themes = _themes(brain, [f["id"] for f in found], terms + narrow) if total >= 8 else []
    days = sorted(f["day"] for f in found)
    res = {
        "subject": subject, "terms": terms, "and": narrow, "kind": kind, "year": year,
        "total": total, "about": sum(f["about"] for f in found), "span": [days[0], days[-1]] if days else None,
        "groups": out_groups, "broad": total > BROAD and not kind,
        "facets": {
            "kinds": [{"key": k, "label": labels.get(k, k), "n": n} for k, n in kinds.most_common()] if len(kinds) > 1 or kind else [],
            "years": [{"year": y, "n": n} for y, n in sorted(years.items(), reverse=True)] if len(years) > 1 or year else [],
            "themes": themes,
        },
        "summary": _offline_summary(subject, narrow, total, out_groups, days),
        "mode": "offline", "by": None, "question": None, "angles": [], "related": [],
    }
    if ai and brain.llm is not None and total and hasattr(brain.llm, "topic"):
        _with_ai(brain, res, found, pats, now)
    with brain.lock:
        brain._event("topic", data={"q": subject[:120], "and": narrow[:5], "n": total})
        brain.db.commit()
    return res


def _offline_summary(subject: str, narrow: list[str], total: int, groups: list[dict], days: list[str]) -> str:
    on = subject.replace("|", " or ") + (f" and {', '.join(narrow)}" if narrow else "")
    if not total:
        return (f"Nothing in your brain names {on} yet. Try another word for it, a shorter one "
                f"(\"asia\" also finds Asian), or check the spelling.")
    parts = ", ".join(f"{g['n']} {g['label'].lower() if g['n'] != 1 else g['label'].lower().rstrip('s')}" for g in groups)
    span = (f", from {days[0][:4]} to {days[-1][:4]}" if days[0][:4] != days[-1][:4] else f", all from {days[0][:4]}")
    about = sum(g["about"] for g in groups)
    tail = (f" {about} of them are about it; the rest mention it." if 0 < about < total
            else " All of them are about it." if about == total and total > 1 else "")
    return f"You have {total} thing{'s' if total != 1 else ''} on {on}{span}: {parts}.{tail}"


def _with_ai(brain, res: dict, found: list[dict], pats: list[re.Pattern], now: datetime) -> None:
    sample = sorted(found, key=lambda f: (not f["about"], -min(f["n"], 20)))[:40]
    try:
        got = brain.llm.topic(res["subject"], res["and"], res["total"], sample, now)
    except Exception as e:  # the offline answer stands
        res["mode"] = f"offline ({getattr(brain.llm, 'name', 'AI')} unavailable: {str(e)[:80]})"
        return
    res["mode"], res["by"] = "ai", getattr(brain.llm, "name", None)
    if got.get("summary"):
        res["summary"] = got["summary"].strip()
    res["question"] = (got.get("question") or "").strip() or None
    texts = {}
    with brain.lock:
        for f in found:
            r = brain._one("SELECT * FROM entries WHERE id=?", (f["id"],))
            texts[f["id"]] = _hay(brain, r, f["title"])
    angles, seen = [], set()
    for a in got.get("angles") or []:
        terms = [t.strip().replace("|", " ") for t in (a.get("terms") or []) if isinstance(t, str) and t.strip()][:3]
        ps = [p for p in map(_pattern, terms) if p]
        n = sum(1 for t in texts.values() if any(p.search(t) for p in ps))
        if ps and 0 < n < res["total"] and a.get("label") and a["label"] not in seen:
            seen.add(a["label"])
            angles.append({"label": a["label"].strip()[:40], "terms": terms, "n": n})
    res["angles"] = angles[:5]
    related = []
    for t in got.get("related") or []:
        if not isinstance(t, str) or not t.strip() or _pattern(t) is None or any(p.match(t) for p in pats):
            continue
        p = _pattern(t)
        with brain.lock:
            rows, _ = _candidates(brain, [t], now)
            n = sum(1 for r in rows if r["id"] not in texts and p.search(_hay(brain, r, _title(brain, r, json.loads(r["meta"] or "{}")))))
        if n and n <= max(10, 2 * res["total"]):  # far more than the topic itself: a different topic, not another name for it
            related.append({"term": t.strip()[:40], "n": n})
    res["related"] = related[:5]
