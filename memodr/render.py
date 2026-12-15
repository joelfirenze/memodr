"""Plain-text renderings shared by the CLI and the MCP server."""
from __future__ import annotations


class Style:
    def __init__(self, color: bool):
        self.on = color

    def _w(self, code: str, s: str) -> str:
        return f"\033[{code}m{s}\033[0m" if self.on else s

    def b(self, s): return self._w("1", s)
    def dim(self, s): return self._w("2", s)
    def amber(self, s): return self._w("33", s)
    def teal(self, s): return self._w("36", s)
    def red(self, s): return self._w("31", s)
    def green(self, s): return self._w("32", s)


def _short(text: str, n: int = 140) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _label(e: dict) -> str:
    """Documents show their title before the opening lines."""
    return f"{e['title']}: {e['text']}" if e.get("title") else e["text"]


def entry_line(e: dict, s: Style) -> str:
    bits = [s.dim(f"#{e['id']} · {e['created_at'][:10]} · {e['ago']}"), _short(_label(e))]
    extra = []
    for l in e.get("loops", []):
        extra.append(f"loop[{l['id']}] {l['status']}" + (f" {l['due_label']}" if l.get("due_label") else ""))
    for p in e.get("predictions", []):
        extra.append(f"prediction[{p['id']}] {round(p['probability'] * 100)}% by {p['resolve_by']}")
    if extra:
        bits.append(s.dim("   ↳ " + " · ".join(extra)))
    return "\n  ".join(bits)


def today(td: dict, s: Style) -> str:
    out = [s.b(f"{td['date_label']}") + s.dim(f"  ·  {td['greeting'].lower()}")]
    q = td["question"]
    out.append("")
    out.append(s.amber("? ") + s.b(q["text"]) + (s.dim("  (answered)") if q["answered"] else s.dim("  → memodr answer \"…\"")))
    out.append("")
    out.append(s.teal(s.b("LOOKING AHEAD")))
    if not td["ahead"]:
        out.append(s.dim("  Nothing needs you today."))
    for c in td["ahead"]:
        tag = {"capsule": "✉", "grade": "◎", "loop": "○"}.get(c["type"], "·")
        idref = {"capsule": f"capsule {c['id']}", "grade": f"prediction {c['id']}", "loop": f"loop {c['id']}"}[c["type"]]
        title = s.red(c["title"]) if c.get("overdue") else c["title"]
        out.append(f"  {tag} {title} {s.dim('· ' + c['context'] + ' · ' + idref)}")
        out.append(f"    {_short(c['text'], 160) if c['type'] != 'capsule' else s.dim('(open it in the app, or: memodr open ' + str(c['id']) + ')')}")
    if td["upcoming"]:
        out.append(s.dim("  Coming up:"))
        for u in td["upcoming"]:
            out.append(s.dim(f"    · {u['when']}: {_short(u['text'], 90)}"))
    out.append("")
    out.append(s.amber(s.b("LOOKING BACK")))
    for c in td["behind"]:
        out.append(f"  ↺ {c['title']} {s.dim('· ' + c['context'])}")
        if c["type"] == "echo":
            for e in c["entries"]:
                out.append(f"    {_short(_label(e), 160)}")
        elif c["type"] in ("resurface", "gem"):
            out.append(f"    {_short(_label(c['entry']), 160)}")
        else:
            out.append(f"    {_short(c['text'], 160)} {s.dim('(loop ' + str(c['id']) + ')')}")
    if td.get("listen", {}).get("items"):
        out.append("")
        out.append(s.amber(s.b("DID YOU LISTEN?")) + s.dim("  → memodr listen ID played|later|skip"))
        out.append(listening(td["listen"], s, limit=3, head=False))
    if td.get("deck"):
        out.append("")
        out.append(deck(td["deck"], s, compact=True))
    if td.get("pile", {}).get("waiting"):
        out.append("")
        out.append(s.amber(s.b("TO READ")) + s.dim(f"  {td['pile']['waiting']} waiting → memodr pile"))
        for lst in td["pile"]["lists"]:
            it = lst["items"][0]
            out.append(f"  {s.dim('[' + str(it['id']) + ']')} {it['title']}" + s.dim(f"  · {lst['name']}, {len(lst['items'])} waiting"))
    if td.get("threads"):
        out.append("")
        out.append(s.amber(s.b("A THREAD TO PULL")) + s.dim("  → memodr threads for more"))
        out.append(threads(td["threads"], s, limit=1, head=False))
    st = td["stats"]
    out.append("")
    cal = f" · calibration (Brier) {st['calibration']}" if st.get("calibration") is not None else ""
    out.append(s.dim(f"Active {st['active_days_14']} of the last 14 days · {st['open_loops']} open loops · "
                     f"{st['loops_closed_week']} closed this week{cal}"))
    out.append(s.dim("That's everything for today."))
    return "\n".join(out)


def horizon(h: dict, s: Style) -> str:
    out = []
    names = [("overdue", "Overdue"), ("today", "Today"), ("week", "This week"), ("later", "Later"),
             ("someday", "Someday"), ("snoozed", "Snoozed")]
    for key, label in names:
        items = h["loops"][key]
        if not items:
            continue
        out.append(s.b(label))
        for l in items:
            when = l.get("due_label") or l.get("snooze_label") or ""
            out.append(f"  ○ [{l['id']}] {_short(l['text'], 110)} {s.dim(when)}")
    if h["predictions"]:
        out.append(s.b("Predictions"))
        for p in h["predictions"]:
            flag = s.amber("grade now") if p["due"] else s.dim(p["countdown"] or "")
            out.append(f"  ◎ [{p['id']}] {round(p['probability'] * 100)}% · {_short(p['claim'], 100)} {flag}")
    if h["capsules"]:
        out.append(s.b("Letters and reviews"))
        for c in h["capsules"]:
            label = "Decision review" if c["is_review"] else "Sealed letter"
            out.append(f"  ✉ [{c['id']}] {label}, written {c['written']} · " + ("ready to open" if c["ready"] else f"opens {c['opens_in']}"))
    return "\n".join(out) or "Nothing ahead. Enjoy it."


def capture(res: dict, s: Style) -> str:
    e = res["entry"]
    out = [s.green("✓ Saved") + s.dim(f" as #{e['id']} ({e['kind']})")]
    for n in res["noticed"]:
        out.append(s.dim("  noticed · ") + n)
    for c in res["connections"]:
        out.append(s.dim(f"  connects to · {c['ago']}: ") + _short(_label(c), 100))
    return "\n".join(out)


def listening(w: dict, s: Style, limit: int | None = None, head: bool = True) -> str:
    items = w["items"]
    if not w["shows"]:
        return "You're not following any shows yet. → memodr follow \"show name\""
    if not items:
        return "Nothing waiting: you've answered for every episode so far."
    out = [s.b(f"{len(items)} episode{'s' if len(items) != 1 else ''} waiting for an answer")] if head else []
    for e in items[:limit]:
        out.append(f"  ♪ {s.b(_short(e['title'], 110))} {s.dim('· episode ' + str(e['id']))}")
        out.append(s.dim(f"    {e['context']}"))
    if limit and len(items) > limit:
        out.append(s.dim(f"  …and {len(items) - limit} more (memodr listen)"))
    return "\n".join(out)


def shows(rows: list[dict], s: Style) -> str:
    if not rows:
        return "You're not following any shows yet. → memodr follow \"show name\""
    out = []
    for r in rows:
        out.append(f"  {s.b(r['title'])} {s.dim('· show ' + str(r['id']))}")
        out.append(s.dim(f"    following since {r['following_since']} · latest episode {r['latest']} · "
                         f"{r['played']} played · {r['waiting']} waiting"))
    return "\n".join(out)


HINTS = {
    "when": "memodr deck {id} read 2014|2010s|this year  ·  reading  ·  not_read  ·  later",
    "finished": "memodr deck {id} finished [2019]  ·  dropped  ·  reading  ·  later",
    "checkin": "memodr deck {id} finished  ·  still  ·  dropped",
}
_BARS = " ▁▂▃▄▅▆▇█"


def reading_map(rows: list[dict], years: int = 30) -> str:
    rows = rows[-years:]
    if not rows:
        return ""
    bars = "".join("·" if not r["n"] else _BARS[min(r["n"], 8)] for r in rows)
    return f"{rows[0]['year']} {bars} {rows[-1]['year']}"


def deck(d: dict, s: Style, compact: bool = False) -> str:
    st = d["stats"]
    streak = st["streak"]
    lvl = f"{st['level']} · {st['points']} points" + (f" · {st['to_next']} to {st['next_level']}" if st["next_level"] else "")
    days = f" · {streak['current']}-day streak" if streak["current"] > 1 else ""
    fairy = f" · {streak['fairy']} Streak Fair{'ies' if streak['fairy'] > 1 else 'y'} on hand" if streak["fairy"] else ""
    out = [s.amber(s.b("READING DECK")) + s.dim(f"  {lvl}{days}{fairy}")]
    c = d["card"]
    if not c:
        out.append(s.dim("  Every card is answered. Tell me what you're reading: memodr deck now \"Title\" --by \"Author\""))
    elif c["type"] == "now":
        out.append(f"  {s.b(c['question'])} {s.dim(c['context'])}")
        out.append(s.dim('    → memodr deck now "Title" --by "Author"   ·   memodr deck nothing'))
    else:
        by = f" by {c['author']}" if c["author"] else ""
        out.append(f"  {s.b(_short(c['title'], 100))}{by} {s.dim('· ' + c['context'])}")
        out.append(f"    {c['question']}" + s.dim("  → " + HINTS[c["type"]].format(id=c["id"])))
    if d["reading"]:
        out.append(s.dim("  Reading now: " + "; ".join(_short(r["title"], 50) for r in d["reading"][:3])))
    if compact:
        return "\n".join(out)
    earned = [f"{b['creature']} {b['name']}" for b in d["badges"] if b["earned"]]
    nxt = next((b for b in d["badges"] if not b["earned"]), None)
    out.append("")
    out.append(s.dim(f"  {st['dated']} books dated · {st['answered']} cards answered · {st['waiting']} of {st['total']} still in the deck"))
    out.append(s.dim(f"  Reading map  {reading_map(d['map'])}"))
    out.append(s.dim("  Badges: " + (", ".join(earned) if earned else "none yet")))
    if nxt:
        out.append(s.dim(f"  Next badge: {nxt['creature']} {nxt['name']}: {nxt['how']}"))
    return "\n".join(out)


def deck_answer(res: dict, s: Style) -> str:
    out = [s.green("✓ ") + res["message"] + (s.amber(f"  +{res['points']}") if res.get("points") else "")]
    rev = res.get("reveal")
    if rev:
        out.append(s.dim("  " + rev["text"] + (" " + rev["next"] if rev.get("next") else "")))
    for b in res.get("new_badges") or []:
        out.append(s.amber(f"  New badge: {b['creature']} {b['name']}. {b['how']}"))
    out.append("")
    out.append(deck(res["deck"], s, compact=True))
    return "\n".join(out)


def pile(p: dict, s: Style, per_list: int | None = None) -> str:
    if not p["lists"]:
        return "Nothing on the pile." if p["waiting"] == 0 else ""
    out = []
    for lst in p["lists"]:
        items = lst["items"]
        out.append(s.b(lst["name"]) + s.dim(f"  · {len(items)}"))
        for it in items[:per_list]:
            meta = " · ".join(x for x in [it["by"], it["when"]] if x)
            out.append("  " + s.dim("[" + str(it["id"]) + "]") + " " + it["title"] + (s.dim("  " + meta) if meta else ""))
        if per_list and len(items) > per_list:
            out.append(s.dim(f"  …and {len(items) - per_list} more"))
        out.append("")
    out.append(s.dim("memodr pile ID read · memodr pile ID shelve · add --comment \"…\" to either"))
    return "\n".join(out)


def pile_answer(res: dict, s: Style) -> str:
    out = [s.green("✓ ") + res["message"] + (s.amber(f"  +{res['points']}") if res.get("points") else "")]
    for b in res.get("new_badges") or []:
        out.append(s.amber(f"  New badge: {b['creature']} {b['name']}. {b['how']}"))
    out.append(s.dim(f"  {res['pile']['waiting']} left on the pile."))
    return "\n".join(out)


def threads(ts: list[dict], s: Style, limit: int | None = None, head: bool = True) -> str:
    out = [s.b("Threads to pull today")] if head else []
    for t in ts[:limit]:
        out.append(f"  ⟡ {s.dim(t['label'] + ' · ')}{t['text']}")
        ids = [f"#{e['id']}" for e in t.get("entries", [])]
        if ids:
            out.append(s.dim("    " + ", ".join(ids)))
    return "\n".join(out) or "No threads today."


def topic(t: dict, s: Style) -> str:
    """What do I have on X, for the terminal."""
    out = [t["summary"], ""]
    for g in t["groups"]:
        out.append(s.b(f"{g['label']} ({g['n']})"))
        for f in g["items"]:
            name = f["title"] or f["excerpt"] or ""
            out.append(f"  {s.dim('#' + str(f['id']) + ' · ' + f['day'])}  {_short(name)}" + ("" if f["about"] else s.dim("  (mentions it)")))
        if g["more"]:
            out.append(s.dim(f"  … and {g['more']} more"))
    if t.get("question"):
        out += ["", t["question"]]
    narrower = [a["label"] for a in t.get("angles", [])] or [x["term"] for x in t["facets"]["themes"]]
    if t["broad"] and narrower:
        out += ["", s.dim("Narrow it: " + ", ".join(narrower[:6]))]
    if t.get("related"):
        out.append(s.dim("Also look for: " + ", ".join(f"{r['term']} ({r['n']})" for r in t["related"])))
    return "\n".join(out)
