"""The reading deck: one small card at a time about the books in your life, so the past fills in and the
present stays current. And threads: thoughts and directions drawn from what you've read, written and heard.

Where the cards come from (stock()):
  shelf      library/reading/favourite-shelves.md, the paper books on the shelves at home
  kindle     the Kindle library list (samples left out)
  playbooks  Play Books books you opened but never reached the end of
  asked      books you tell it you're reading now

A card asks one thing: have you read this, and roughly when? Did you finish that one? How's the one you're
reading going? An answer with a date puts the book into Memodr on that date (kind 'book', source
'reading-deck'), so the reading map fills in, echoes find it, and connections reach across the years.

It's meant to feel like a game rather than homework (with a nod to 750 Words): points for every answer,
levels from Browser to Keeper of the Long Now, creature badges, and a daily streak that the Streak Fairy
forgives a missed day of now and then. "Ask me later" is always fine and costs nothing.
"""
from __future__ import annotations

import json
import random
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from .books import from_kindle_page
from .parse import dfmt
from .brain import ago, iso, to_date, to_dt
from .textsim import tokens

ASK_AGAIN_DAYS = 21   # "ask me later"
CHECK_IN_DAYS = 14    # how long before asking how a book you're reading is going
NOW_EVERY_DAYS = 7    # how often to ask what you're reading
FAIRY_EVERY = 5       # a Streak Fairy for every five days in a row (up to two at a time)

POINTS = {"year": 10, "month": 10, "decade": 6, "undated": 3, "not_read": 2, "reading": 5, "finished": 8,
          "still": 2, "dropped": 3, "line": 5, "now": 5, "now_none": 1, "first_today": 3,
          "comment": 5, "comment_more": 1, "pile_read": 8, "shelve": 1, "back": 2}
COME_BACK = "Come back to"  # the To read list for books you want to return to
LEVELS = [(0, "Browser"), (40, "Reader"), (120, "Bookworm"), (300, "Librarian"), (700, "Archivist"),
          (1500, "Keeper of the Long Now")]
# (id, creature, name, what earns it). Checked against stats() after every answer.
BADGES = [
    ("snail", "🐌", "Patient Snail", "Answered your first card. Every library starts with one book."),
    ("squirrel", "🐿️", "Shelf Squirrel", "Put a date on 10 books."),
    ("tortoise", "🐢", "Deep-Time Tortoise", "Dated a book you read ten or more years ago."),
    ("dinosaur", "🦕", "Time-Travelling Dinosaur", "Dated books in three different decades."),
    ("hedgehog", "🦔", "Here-and-Now Hedgehog", "Told Memodr what you're reading three times."),
    ("octopus", "🐙", "Ink Octopus", "Wrote about 10 books."),
    ("fox", "🦊", "Finishing Fox", "Finished 5 books."),
    ("wren", "🐦", "Seven-Day Wren", "Answered a card seven days in a row."),
    ("eagle", "🦅", "Far-Sighted Eagle", "Read 5 things from your To read pile."),
    ("owl", "🦉", "Library Owl", "Put a date on 50 books."),
    ("cartographer", "🗺️", "Shelf Cartographer", "Dated a book from every theme on the shelves at home."),
    ("flamingo", "🦩", "Thirty-Day Flamingo", "Answered a card thirty days in a row."),
    ("dragon", "🐉", "Paper Dragon", "Put a date on 100 books."),
    ("whale", "🐋", "Hundred-Day Whale", "Answered a card a hundred days in a row."),
]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


# ── stocking the deck ──────────────────────────────────────────────────────
def same_book(title: str, author: str | None) -> str:
    """One card per book wherever it turns up: main title (before any subtitle) and first author's surname."""
    main = re.split(r"[:(]", title)[0]
    first = re.split(r",|;|&| and ", re.sub(r"\([^)]*\)", "", author or ""))[0].split()
    return "book:" + re.sub(r"[^a-z0-9]+", "", (main + (first[-1] if first else "")).lower())


def short_title(title: str, n: int = 80) -> str:
    """Kindle's 'Title: Subtitle (A Series Name Book 3)' -> 'Title: Subtitle', and just 'Title' if that's still long."""
    t = re.sub(r"\s*\([^)]*\)\s*$", "", title).strip() or title
    return t if len(t) <= n else t.split(":")[0].strip()


def shelf_books(text: str) -> list[tuple[str, str, str]]:
    """(title, author, theme) from favourite-shelves.md: '- Title; Another — Author' under '## Theme'."""
    out, theme = [], None
    for line in text.splitlines():
        if line.startswith("## "):
            theme = line[3:].strip()
            continue
        if not line.startswith("- ") or not theme:
            continue
        titles, _, author = line[2:].partition(" — ")
        author = re.sub(r"\s*\([^)]*\)", "", author).strip()
        for t in titles.split(";"):
            t = t.replace("(?)", "").strip()
            if t and "…" not in t and "..." not in t:
                out.append((t, author, theme))
    return out


def stock(brain, shelf_md: Path | None = None, kindle_txt: Path | None = None, now: datetime | None = None) -> dict:
    """Add a card for every book not seen before. Safe to run again: known books only gain what's new about
    them (a shelf theme, a Play Books entry)."""
    now = now or datetime.now()
    found = []  # key, title, author, origin, shelf theme, entry id
    if shelf_md and Path(shelf_md).exists():
        for title, author, theme in shelf_books(Path(shelf_md).read_text(encoding="utf-8")):
            found.append((same_book(title, author), title, author, "shelf", theme, None))
    if kindle_txt and Path(kindle_txt).exists():
        for b in from_kindle_page(Path(kindle_txt).read_text(encoding="utf-8")):
            if b["ownership"] != "sample":
                author = ", ".join(b["authors"])
                found.append((same_book(b["title"], author), short_title(b["title"]), author, "kindle", None, None))
    with brain.lock:
        for r in brain._q("SELECT id, meta FROM entries WHERE kind='book' AND source='play-books'"):
            m = json.loads(r["meta"] or "{}")
            if m.get("title") and m.get("depth") != "to the end" and m.get("ownership") != "sample":
                found.append((same_book(m["title"], m.get("author")), m["title"], m.get("author") or "",
                              "playbooks", None, r["id"]))
        added = 0
        for key, title, author, origin, theme, eid in found:
            row = brain._one("SELECT * FROM cards WHERE key=?", (key,))
            if row is None:
                brain.db.execute("INSERT INTO cards(key,title,author,origin,shelf,entry_id,created_at) VALUES(?,?,?,?,?,?,?)",
                                 (key, title, author, origin, theme, eid, iso(now)))
                added += 1
                continue
            if theme and not row["shelf"]:
                brain.db.execute("UPDATE cards SET shelf=? WHERE id=?", (theme, row["id"]))
            if eid and not row["entry_id"] and row["status"] == "waiting":  # Play Books knows when you last opened it
                brain.db.execute("UPDATE cards SET entry_id=?, origin='playbooks' WHERE id=?", (eid, row["id"]))
        brain.db.commit()
        total = brain._one("SELECT count(*) n FROM cards")["n"]
    return {"added": added, "total": total}


def _library(brain) -> Path | None:
    folder = Path(brain.path).resolve().parent.parent / "library" / "reading"
    return folder if folder.is_dir() else None


def ensure_stocked(brain) -> None:
    """Restock when the shelf list, the Kindle list or the Play Books import has changed."""
    folder = _library(brain)
    if not folder:
        return
    shelf = folder / "favourite-shelves.md"
    kindle = max(folder.glob("source/kindle-library-*.txt"), default=None)
    with brain.lock:
        books = brain._one("SELECT count(*) n FROM entries WHERE kind='book' AND source='play-books'")["n"]
    sig = [p.stat().st_mtime if p and p.exists() else 0 for p in (shelf, kindle)] + [books]
    if brain.kv_get("deck:stocked") != sig:
        stock(brain, shelf, kindle)
        with brain.lock:
            brain.kv_set("deck:stocked", sig)
            brain.db.commit()


# ── when ───────────────────────────────────────────────────────────────────
def parse_when(s: str, now: datetime) -> tuple[datetime, str, str]:
    """'2014', '2014-05', '2010s', 'this year', 'last year', 'now' -> (date it goes in Memodr, precision, words)."""
    s = (s or "").strip().lower()
    y = now.year
    if s in ("now", "today", "just now"):
        return now.replace(microsecond=0), "day", f"on {now.day} {MONTHS[now.month - 1]} {now.year}"
    s = {"this year": str(y), "last year": str(y - 1)}.get(s, s)
    if m := re.fullmatch(r"(\d{4})s", s):
        d0 = int(m[1]) - int(m[1]) % 10
        when = min(datetime(d0 + 5, 1, 1, 9, 0), now.replace(microsecond=0))
        return when, "decade", f"in the {d0}s"
    if m := re.fullmatch(r"(\d{4})(?:-(\d{1,2}))?", s):
        yy, mm = int(m[1]), int(m[2]) if m[2] else None
        if not 1900 <= yy <= y or (mm and not 1 <= mm <= 12):
            raise ValueError(f"{s} isn't a year I can use")
        when = datetime(yy, mm or 7, 15 if mm else 1, 9, 0)
        when = min(when, now.replace(microsecond=0))
        return when, "month" if mm else "year", f"in {MONTHS[mm - 1]} {yy}" if mm else f"in {yy}"
    raise ValueError(f"'{s}' isn't a when I understand: try 2014, 2014-05 or 2010s")


def eras(now: datetime) -> list[dict]:
    y = now.year
    out = [{"label": "This year", "when": str(y)}, {"label": "Last year", "when": str(y - 1)}]
    d = y - y % 10
    for decade in range(d, 1970, -10):
        out.append({"label": f"{decade}s", "when": f"{decade}s"})
    return out


# ── cards ──────────────────────────────────────────────────────────────────
def _month(s: str) -> str:
    d = to_date(s)
    return f"{MONTHS[d.month - 1]} {d.year}"


def _card(brain, r, now: datetime) -> dict:
    c = {"id": r["id"], "title": r["title"], "author": r["author"] or "", "origin": r["origin"],
         "shelf": r["shelf"], "status": r["status"], "asked": r["asked"]}
    if r["status"] == "reading":
        c.update(type="checkin", question="How's it going?",
                 context=f"You said you were reading it {ago(to_dt(r['answered_at']), now)}" if r["answered_at"] else "")
    elif r["origin"] == "playbooks" and r["entry_id"]:
        e = brain._one("SELECT created_at, meta FROM entries WHERE id=?", (r["entry_id"],))
        m = json.loads(e["meta"] or "{}") if e else {}
        where = f", {m['reached']}" if m.get("reached") else ""
        c.update(type="finished", question="Did you finish it?", entry_id=r["entry_id"],
                 context=f"Play Books · last opened in {_month(e['created_at'])}{where}" if e else "Play Books")
    else:
        where = f"On the shelves at home · {r['shelf']}" if r["shelf"] else "In your Kindle library"
        c.update(type="when", question="Have you read it? When, roughly?", context=where, eras=eras(now))
    return c


def _hot_words(brain, now: datetime, days: int = 45) -> Counter:
    """Words from what you've been writing, reading and hearing lately (the shelf list itself left out)."""
    rows = brain._q("SELECT text FROM entries WHERE created_at >= ? AND kind NOT IN ('report') "
                    "AND id NOT IN (SELECT entry_id FROM tags WHERE tag IN ('favourite-books','influences')) "
                    "ORDER BY created_at DESC LIMIT 60",
                    (iso(now - timedelta(days=days)),))
    hot: Counter = Counter()
    for r in rows:
        hot.update(set(tokens(r["text"][:4000])))
    return hot


def _answered_today(brain, now: datetime) -> int:
    return brain._one("SELECT count(*) n FROM events WHERE type='card' AND substr(at,1,10)=?",
                      (now.date().isoformat(),))["n"]


def pick(brain, now: datetime | None = None) -> dict | None:
    """Today's card: a check-in on what you're reading if one is due, then (weekly) what are you reading
    now, then a book from the past. The same card all day until you answer it or ask for another."""
    now = now or datetime.now()
    with brain.lock:
        r = brain._one("SELECT * FROM cards WHERE status='reading' AND ask_after <= ? ORDER BY ask_after LIMIT 1", (iso(now),))
        if r:
            return _card(brain, r, now)
        last = brain.kv_get("deck:now_asked")
        if not last or (now.date() - date.fromisoformat(last)).days >= NOW_EVERY_DAYS:
            reading = [x["title"] for x in brain._q("SELECT title FROM cards WHERE status='reading' ORDER BY answered_at DESC")]
            return {"id": "now", "type": "now", "question": "What are you reading at the moment?",
                    "context": ("Still on " + ", ".join(reading[:2]) + "?") if reading else
                               "A book, a long read, anything. Memodr will check in on it in a couple of weeks.",
                    "reading": reading}
        cands = brain._q("SELECT * FROM cards WHERE status='waiting' AND (ask_after IS NULL OR ask_after <= ?) "
                         "ORDER BY id", (iso(now),))
        if not cands:
            return None
        hot = _hot_words(brain, now)
        rng = random.Random(now.date().toordinal() * 1000 + _answered_today(brain, now))
        weights = [(3 if c["shelf"] else 2 if c["origin"] == "playbooks" else 1)
                   * (2 if hot and set(tokens(c["title"])) & set(hot) else 1) / (1 + c["asked"]) for c in cands]
        return _card(brain, rng.choices(cands, weights=weights, k=1)[0], now)


# ── answers ────────────────────────────────────────────────────────────────
def _book_entry(brain, card, when: datetime, precision: str, label: str, now: datetime, state: str = "read") -> int:
    key = f"read:{card['key']}"
    where = (f" On the shelves at home, under {card['shelf']}." if card["shelf"] else
             " In the Kindle library." if card["origin"] == "kindle" else "")
    said = f"as remembered on {now.day} {MONTHS[now.month - 1]} {now.year}"
    first = (f"Started reading {label}." if state == "reading" else f"Read {label}, {said}.") + where
    body = (f"*{card['author']}*\n\n" if card["author"] else "") + first
    eid = brain.import_document(
        card["title"], body, created_at=when, key=key, kind="book", source="reading-deck",
        tags=["books", "reading-deck"] + (["favourite-books"] if card["shelf"] else []),
        meta={"author": card["author"] or None, "precision": precision, "read_when": label, "shelf": card["shelf"],
              "origin": card["origin"], "depth": state})
    if eid is None:
        eid = brain._one("SELECT id FROM entries WHERE json_extract(meta,'$.import_key')=?", (key,))["id"]
    brain.db.execute("UPDATE entries SET ref_id=? WHERE ref_id IS NULL AND id IN (SELECT json_extract(data,'$.entry') "
                     "FROM events WHERE type='card' AND ref_type='card' AND ref_id=? "
                     "AND json_extract(data,'$.action')='comment')", (eid, card["id"]))
    return eid


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _title(r) -> str:
    m = json.loads(r["meta"] or "{}")
    if m.get("title"):
        return short_title(m["title"], 110)
    first = r["text"].strip().split("\n", 1)[0]
    return first if len(first) <= 90 else first[:88].rsplit(" ", 1)[0] + "…"


def reveal(brain, eid: int, now: datetime) -> dict:
    """What a newly dated book lands next to: how many books that year, and something else from that time."""
    e = brain._one("SELECT * FROM entries WHERE id=?", (eid,))
    meta = json.loads(e["meta"] or "{}")
    when = to_dt(e["created_at"])
    decade = meta.get("precision") == "decade"
    lo, hi = (when.year - 5, when.year + 4) if decade else (when.year, when.year)
    span = f"the {lo}s" if decade else str(lo)
    n = brain._one("SELECT count(*) n FROM entries WHERE kind='book' AND CAST(substr(created_at,1,4) AS INT) BETWEEN ? AND ?",
                   (lo, hi))["n"]
    out = {"year": when.year, "text": f"That's your {_ordinal(n)} book in {span}."}
    near = brain._q("SELECT * FROM entries WHERE kind IN ('article','report','episode','book') AND id != ? "
                    "AND CAST(substr(created_at,1,4) AS INT) BETWEEN ? AND ?", (eid, lo, hi))
    if not near:
        return out
    idx = brain.index(wait=False)  # still being built? Then any neighbour from that time will do
    scores = dict(idx.similar_to_text(f"{_title(e)} {meta.get('author') or ''}", exclude={eid}, k=80)) if idx else {}
    best = max(near, key=lambda r: (scores.get(r["id"], 0), r["kind"] == "article", r["id"] % 97))
    kind = best["kind"]
    t = _title(best)
    m = json.loads(best["meta"] or "{}")
    month = _month(best["created_at"])
    if kind == "article":
        line = f"In {month} you wrote “{t}”."
    elif kind == "report":
        line = f"In {month}, {m.get('publication') or 'someone'} published “{t}”."
    elif kind == "episode":
        line = f"In {month} you heard “{t}”."
    else:
        line = f"Around then you were also reading “{t}” ({month})."
    out.update(next=line, next_id=best["id"])
    return out


def answer(brain, card_id: int, action: str, when: str | None = None, line: str | None = None,
           now: datetime | None = None, comment: str | None = None) -> dict:
    """read [when] · finished [when] · reading · still · dropped · not_read · later · back · line (with line=...)
    · comment (with comment=...). Any answer can carry a comment too."""
    now = now or datetime.now()
    before = badges(brain, now)
    comment = (comment or "").strip()
    if action == "comment":
        msg, pts, eid = _comment(brain, card_id, comment, now)
        return _after(brain, before, now, msg=msg, points=pts, entry_id=eid, card_id=card_id, commented=True)
    msg, pts, eid, rev = _apply(brain, card_id, action, when, line, now)
    if comment:
        m2, p2, eid = _comment(brain, card_id, comment, now)
        msg, pts = f"{msg} {m2}", pts + p2
    with brain.lock:
        r = brain._one("SELECT status, line FROM cards WHERE id=?", (card_id,))
    ask_line = bool(eid and r["status"] == "read" and not r["line"] and not comment)  # worth asking what stuck
    return _after(brain, before, now, msg=msg, points=pts, entry_id=eid, reveal=rev, card_id=card_id,
                  ask_line=ask_line, status=r["status"], commented=bool(comment))


def _comment(brain, card_id: int, text: str, now: datetime) -> tuple[str, int, int | None]:
    """Commentary on a book, kept in Memodr as a dated thought on it. If the book isn't in Memodr yet, it's a note
    naming the book, and it joins the book when you date it. Returns (message, points, the book's entry id)."""
    text = (text or "").strip()
    if not text:
        raise ValueError("an empty comment: a line or two is plenty")
    with brain.lock:
        r = brain._one("SELECT * FROM cards WHERE id=?", (card_id,))
        if not r:
            raise KeyError(f"no card {card_id}")
        before = r["line"] or brain._one("SELECT 1 FROM events WHERE type='card' AND ref_type='card' AND ref_id=? "
                                         "AND json_extract(data,'$.action')='comment'", (card_id,))
        if r["entry_id"]:
            res = brain.capture(text, source="reading-deck", kind="reflection", ref_id=r["entry_id"], now=now)
        else:
            by = f" ({r['author']})" if r["author"] else ""
            res = brain.capture(f"On “{r['title']}”{by}: {text} #books", source="reading-deck", now=now)
        pts = POINTS["comment_more"] if before else POINTS["comment"]
        brain._event("card", "card", card_id, data={"action": "comment", "points": pts, "entry": res["entry"]["id"]}, at=now)
        brain.db.commit()
    return "Your comment is kept with it.", pts, r["entry_id"]


def _apply(brain, card_id: int, action: str, when: str | None, line: str | None, now: datetime):
    action = {"yes": "read", "no": "not_read", "not-read": "not_read", "notread": "not_read", "skip": "later",
              "finish": "finished", "done": "finished", "drop": "dropped", "stop": "dropped",
              "going": "still", "now": "reading"}.get(action, action)
    with brain.lock:
        r = brain._one("SELECT * FROM cards WHERE id=?", (card_id,))
        if not r:
            raise KeyError(f"no card {card_id}")
        card, eid, pts, msg, rev = dict(r), r["entry_id"], 0, "", None
        first = not brain._one("SELECT 1 FROM events WHERE type='card' AND substr(at,1,10)=? "
                               "AND json_extract(data,'$.points') > 0", (now.date().isoformat(),))
        if action in ("read", "finished"):
            if r["origin"] == "playbooks" and eid and r["status"] == "waiting":
                if when:
                    dt, precision, label = parse_when(when, now)
                else:
                    dt, precision, label = to_dt(brain._one("SELECT created_at FROM entries WHERE id=?", (eid,))["created_at"]), "about", "around when you last opened it"
                brain.amend_document(eid, f"Finished {label}.", {"finished": True, "finished_when": label})
                pts, msg = POINTS["finished"], f"Finished {label}."
            elif r["status"] == "reading":
                dt, precision, label = parse_when(when or "now", now)
                if eid:
                    brain.amend_document(eid, f"Finished {label}.", {"finished": True, "finished_when": label, "depth": "read"})
                pts, msg = POINTS["finished"], f"Finished {label}. Nicely done."
            elif when:
                dt, precision, label = parse_when(when, now)
                eid = _book_entry(brain, card, dt, precision, label, now)
                pts, msg = POINTS.get(precision, POINTS["year"]), f"Read {label}. It's in Memodr on that date now."
                rev = reveal(brain, eid, now)
            else:
                dt, precision, label = None, None, None
                pts, msg = POINTS["undated"], "Read, at some point. Add a year any time to put it on the map."
            brain.db.execute("UPDATE cards SET status='read', read_at=?, precision=?, entry_id=?, answered_at=?, ask_after=NULL "
                             "WHERE id=?", (iso(dt) if dt else None, precision, eid, iso(now), card_id))
            if action == "finished" or r["status"] == "reading" or r["origin"] == "playbooks":
                action = "finished"
        elif action == "reading":
            if not eid:
                eid = _book_entry(brain, card, now.replace(microsecond=0), "day",
                                  f"in {MONTHS[now.month - 1]} {now.year}", now, state="reading")
            elif r["status"] != "reading":
                brain.amend_document(eid, f"Picked up again in {MONTHS[now.month - 1]} {now.year}.", {"depth": "reading"})
            brain.db.execute("UPDATE cards SET status='reading', entry_id=?, answered_at=?, ask_after=? WHERE id=?",
                             (eid, iso(now), iso(now + timedelta(days=CHECK_IN_DAYS)), card_id))
            pts, msg = POINTS["reading"], f"On your bedside table. I'll check in around {dfmt(now + timedelta(days=CHECK_IN_DAYS), '%-d %B')}."
        elif action == "still":
            brain.db.execute("UPDATE cards SET ask_after=?, asked=asked+1 WHERE id=?",
                             (iso(now + timedelta(days=CHECK_IN_DAYS)), card_id))
            pts, msg = POINTS["still"], "Good. I'll ask again in a couple of weeks."
        elif action == "dropped":
            if eid:
                said = f"on {now.day} {MONTHS[now.month - 1]} {now.year}" if r["status"] == "reading" else "unfinished"
                brain.amend_document(eid, f"Put down {said}.", {"finished": False})
            brain.db.execute("UPDATE cards SET status='dropped', answered_at=?, ask_after=NULL WHERE id=?", (iso(now), card_id))
            pts, msg = POINTS["dropped"], "Put down. Not every book is for every year."
        elif action == "not_read":
            brain.db.execute("UPDATE cards SET status='not_read', answered_at=? WHERE id=?", (iso(now), card_id))
            pts, msg = POINTS["not_read"], "Not yet. It'll wait."
        elif action == "back":  # off the deck, onto the To read pile, for when you're ready
            if eid and r["status"] == "reading":
                brain.amend_document(eid, f"Set aside on {now.day} {MONTHS[now.month - 1]} {now.year}, to come back to.")
            brain.db.execute(
                "INSERT INTO pile(key, entry_id, title, author, kind, series, why, added_at) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET status='waiting', answered_at=NULL, entry_id=coalesce(pile.entry_id, excluded.entry_id)",
                (f"card:{r['key']}", eid, r["title"], r["author"] or None, "book", COME_BACK,
                 "From the reading deck: you wanted to come back to it.", iso(now)))
            brain.db.execute("UPDATE cards SET status='back', answered_at=?, ask_after=NULL WHERE id=?", (iso(now), card_id))
            pts, msg = POINTS["back"], f"On your To read pile, under “{COME_BACK}”, for whenever you're ready."
        elif action == "later":
            brain.db.execute("UPDATE cards SET ask_after=?, asked=asked+1 WHERE id=?",
                             (iso(now + timedelta(days=ASK_AGAIN_DAYS)), card_id))
            msg = "Back in the deck for another day."
        elif action == "line":
            line = (line or "").strip()
            if not line:
                raise ValueError("what stuck? a line is plenty")
            if eid:
                brain.amend_document(eid, f"## What stuck\n\n{line}", {"stuck": line})
            pts = 0 if r["line"] else POINTS["line"]
            brain.db.execute("UPDATE cards SET line=? WHERE id=?", (line, card_id))
            msg = "Kept. That line will come back to you."
        else:
            raise ValueError(f"unknown answer {action}: use read, finished, reading, still, dropped, not_read, later, back or line")
        if pts and first and action != "line":
            pts += POINTS["first_today"]
        brain._event("card", "card", card_id, data={"action": action, "points": pts}, at=now)
        brain.db.commit()
    return msg, pts, eid, rev


def add_now(brain, title: str, author: str | None = None, now: datetime | None = None) -> dict:
    """You're reading this now: it goes into Memodr today, and the deck checks in on it in two weeks."""
    now = now or datetime.now()
    title = (title or "").strip()
    if not title:
        raise ValueError("which book?")
    author = (author or "").strip()
    key = same_book(title, author)
    before = badges(brain, now)
    with brain.lock:
        r = brain._one("SELECT * FROM cards WHERE key=?", (key,))
        if r is None:
            brain.db.execute("INSERT INTO cards(key,title,author,origin,created_at) VALUES(?,?,?,?,?)",
                             (key, title, author, "asked", iso(now)))
            r = brain._one("SELECT * FROM cards WHERE key=?", (key,))
        brain.kv_set("deck:now_asked", now.date().isoformat())
        msg, pts, eid, _ = _apply(brain, r["id"], "reading", None, None, now)
        brain._event("card", "card", r["id"], data={"action": "now", "points": POINTS["now"]}, at=now)
        brain.db.commit()
    return _after(brain, before, now, msg=msg, points=pts + POINTS["now"], entry_id=eid, card_id=r["id"])


def nothing_new(brain, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    before = badges(brain, now)
    with brain.lock:
        brain.kv_set("deck:now_asked", now.date().isoformat())
        brain._event("card", None, None, data={"action": "now_none", "points": POINTS["now_none"]}, at=now)
        brain.db.commit()
    return _after(brain, before, now, msg="Noted. I'll ask again next week.", points=POINTS["now_none"])


def _after(brain, before: set, now: datetime, **res) -> dict:
    earned = badges(brain, now)
    new = [b for b in all_badges(brain, now) if b["id"] in earned - before]
    return dict(res, message=res.pop("msg", ""), new_badges=new, deck=deck(brain, now))


# ── score ──────────────────────────────────────────────────────────────────
def streak(days: set[date], today: date) -> dict:
    """Days in a row with an answered card. Every five in a row earns a Streak Fairy (two at most), who
    covers a missed day so the streak survives it."""
    cur = best = fairy = 0
    saved: list[str] = []
    d = min(days) if days else today
    while d <= today:
        if d in days:
            cur += 1
            best = max(best, cur)
            if cur % FAIRY_EVERY == 0:
                fairy = min(fairy + 1, 2)
        elif d != today and cur:
            if fairy:
                fairy -= 1
                saved.append(d.isoformat())
            else:
                cur = 0
        d += timedelta(days=1)
    return {"current": cur, "best": best, "fairy": fairy, "saved": saved[-3:], "today": today in days}


def stats(brain, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    with brain.lock:
        ev = brain._q("SELECT at, ref_type, ref_id, data FROM events WHERE type='card'")
        cards = brain._q("SELECT id, status, origin, shelf, read_at, precision, line FROM cards")
        piled = brain._one("SELECT count(*) n FROM pile WHERE status='waiting'")["n"]
    data = [(to_dt(e["at"]).date(), json.loads(e["data"] or "{}")) for e in ev]
    wrote = {c["id"] for c in cards if c["line"]} | {e["ref_id"] for e in ev if e["ref_type"] == "card"
                                                      and json.loads(e["data"] or "{}").get("action") == "comment"}
    points = sum(d.get("points", 0) for _, d in data)
    days = {day for day, d in data if d.get("points", 0) > 0}
    dated = [c for c in cards if c["status"] == "read" and c["read_at"]]
    level_i = max(i for i, (p, _) in enumerate(LEVELS) if points >= p)
    nxt = LEVELS[level_i + 1] if level_i + 1 < len(LEVELS) else None
    themes = {c["shelf"] for c in cards if c["shelf"]}
    return {
        "points": points, "level": LEVELS[level_i][1],
        "next_level": nxt[1] if nxt else None, "to_next": nxt[0] - points if nxt else 0,
        "progress": round((points - LEVELS[level_i][0]) / (nxt[0] - LEVELS[level_i][0]), 3) if nxt else 1.0,
        "streak": streak(days, now.date()),
        "answered": sum(1 for _, d in data if d.get("points", 0) > 0),
        "dated": len(dated),
        "deep": any(to_dt(c["read_at"]).date() <= now.date() - timedelta(days=3652) for c in dated),
        "decades": len({to_dt(c["read_at"]).year // 10 for c in dated}),
        "lines": len(wrote),
        "pile_read": sum(1 for _, d in data if d.get("action") == "pile_read"), "pile": piled,
        "finished": sum(1 for _, d in data if d.get("action") == "finished"),
        "nows": sum(1 for _, d in data if d.get("action") == "now"),
        "themes": len(themes), "themes_dated": len({c["shelf"] for c in dated if c["shelf"]}),
        "waiting": sum(1 for c in cards if c["status"] == "waiting"),
        "total": len(cards),
    }


def badges(brain, now: datetime, s: dict | None = None) -> set[str]:
    s = s or stats(brain, now)
    best = s["streak"]["best"]
    tests = {"snail": s["answered"] >= 1, "squirrel": s["dated"] >= 10, "owl": s["dated"] >= 50,
             "dragon": s["dated"] >= 100, "tortoise": s["deep"], "dinosaur": s["decades"] >= 3,
             "hedgehog": s["nows"] >= 3, "octopus": s["lines"] >= 10, "fox": s["finished"] >= 5,
             "eagle": s["pile_read"] >= 5,
             "wren": best >= 7, "flamingo": best >= 30, "whale": best >= 100,
             "cartographer": s["themes"] > 0 and s["themes_dated"] >= s["themes"]}
    return {k for k, ok in tests.items() if ok}


def all_badges(brain, now: datetime, s: dict | None = None) -> list[dict]:
    have = badges(brain, now, s)
    return [{"id": b, "creature": c, "name": n, "how": h, "earned": b in have} for b, c, n, h in BADGES]


def reading_map(brain, now: datetime, since: int | None = None) -> list[dict]:
    """Books per year, from the first dated one to now: the empty years are the game."""
    with brain.lock:
        rows = brain._q("SELECT substr(created_at,1,4) y, count(*) n, "
                        "sum(json_extract(meta,'$.precision') IN ('decade','about')) rough "
                        "FROM entries WHERE kind='book' GROUP BY y")
    counts = {int(r["y"]): (r["n"], r["rough"] or 0) for r in rows}
    first = min([*counts, since or now.year - 25])
    return [{"year": y, "n": counts.get(y, (0, 0))[0], "rough": counts.get(y, (0, 0))[1]}
            for y in range(first, now.year + 1)]


def deck(brain, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    ensure_stocked(brain)
    s = stats(brain, now)
    with brain.lock:
        reading = [{"id": r["id"], "title": r["title"], "author": r["author"]} for r in brain._q(
            "SELECT id, title, author FROM cards WHERE status='reading' ORDER BY answered_at DESC")]
    return {"card": pick(brain, now), "stats": s, "badges": all_badges(brain, now, s), "reading": reading,
            "map": reading_map(brain, now)}


# ── to read: lists of things to get to, each read or shelved ────────────────
def pile_add(brain, entry_ids, why: str | None = None, series: str | None = None, now: datetime | None = None) -> int:
    """Put entries already in Memodr (reports, books, articles) on the To read pile. Returns how many were new."""
    now = now or datetime.now()
    n = 0
    with brain.lock:
        for eid in entry_ids:
            e = brain._one("SELECT * FROM entries WHERE id=?", (eid,))
            if not e:
                raise KeyError(f"no entry {eid}")
            m = json.loads(e["meta"] or "{}")
            n += brain.db.execute(
                "INSERT OR IGNORE INTO pile(key, entry_id, title, author, url, kind, series, published, why, added_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (f"entry:{eid}", eid, _title(e), m.get("author"), m.get("url"), e["kind"],
                 series or m.get("series") or m.get("publication"), e["created_at"][:10], (why or "").strip() or None,
                 iso(now))).rowcount
        brain.db.commit()
    return n


def pile_add_items(brain, items: list[dict], series: str, why: str | None = None, now: datetime | None = None) -> int:
    """Line up things that aren't in Memodr yet (a course's readings, say), in the order given. Each item:
    {title, url, author?, kind?, why?, key?}. They come into Memodr only once you've read them."""
    now = now or datetime.now()
    n = 0
    with brain.lock:
        for i, it in enumerate(items, 1):
            title = (it.get("title") or "").strip()
            if not title:
                raise ValueError(f"item {i} has no title")
            key = it.get("key") or f"url:{it.get('url') or series + ':' + title}"
            n += brain.db.execute(
                "INSERT OR IGNORE INTO pile(key, title, author, url, kind, series, position, published, why, added_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (key, title, it.get("author"), it.get("url"), it.get("kind") or "reading", series,
                 it.get("position", i), it.get("published"), (it.get("why") or why or "").strip() or None,
                 iso(now))).rowcount
        brain.db.commit()
    return n


def _pile_item(r) -> dict:
    pub = r["published"] or ""
    when = _month(pub) if len(pub) >= 10 else f"{MONTHS[int(pub[5:7]) - 1]} {pub[:4]}" if len(pub) == 7 else pub
    return {"id": r["id"], "entry_id": r["entry_id"], "title": r["title"], "by": r["author"] or "", "url": r["url"],
            "kind": r["kind"] or "", "series": r["series"] or "", "when": when, "why": r["why"] or "",
            "position": r["position"], "status": r["status"]}


def pile(brain, now: datetime | None = None, status: str = "waiting") -> dict:
    """The To read pile as lists (series), newest list first. Within a list: course order if it has one, else newest
    first. status='read' or 'shelved' shows what's come off it."""
    with brain.lock:
        rows = brain._q("SELECT * FROM pile WHERE status=? ORDER BY "
                        + ("position IS NULL, position, published DESC, id" if status == "waiting" else "answered_at DESC"),
                        (status,))
        counts = {r["status"]: r["n"] for r in brain._q("SELECT status, count(*) n FROM pile GROUP BY status")}
        added = {r["series"]: r["a"] for r in brain._q("SELECT series, max(added_at) a FROM pile GROUP BY series")}
    lists: dict[str, list] = {}
    for r in rows:
        lists.setdefault(r["series"] or "To read", []).append(_pile_item(r))
    order = sorted(lists, key=lambda k: added.get(k if k != "To read" else None) or "", reverse=True)
    return {"lists": [{"name": k, "items": lists[k]} for k in order], "counts": counts,
            "waiting": counts.get("waiting", 0)}


def _pile_note(brain, r, text: str, now: datetime) -> int:
    """A thought on something from the pile: with it if it's in Memodr, otherwise a note naming it, which joins it
    once you've read it."""
    if r["entry_id"]:
        return brain.capture(text, source="reading-deck", kind="reflection", ref_id=r["entry_id"], now=now)["entry"]["id"]
    by = f" ({r['author']})" if r["author"] else ""
    return brain.capture(f"On “{r['title']}”{by}: {text}", source="reading-deck", now=now)["entry"]["id"]


def pile_answer(brain, pile_id: int, action: str, comment: str | None = None, now: datetime | None = None) -> dict:
    """read · shelve · back (onto the pile again) · comment (with comment=...). Read and shelve can carry a comment."""
    now = now or datetime.now()
    action = {"read it": "read", "shelve it": "shelve", "shelf": "shelve", "unshelve": "back"}.get(action, action)
    if action not in ("read", "shelve", "back", "comment"):
        raise ValueError(f"unknown answer {action}: use read, shelve, back or comment")
    comment = (comment or "").strip()
    if action == "comment" and not comment:
        raise ValueError("an empty comment: a line or two is plenty")
    before = badges(brain, now)
    with brain.lock:
        r = brain._one("SELECT * FROM pile WHERE id=?", (pile_id,))
        if not r:
            raise KeyError(f"nothing on the pile with id {pile_id}")
        pts, notes, eid = 0, [], r["entry_id"]
        if action == "read":
            if r["status"] == "read":
                raise ValueError("already read: add a comment instead")
            where = r["series"] or ""
            said = f"Read “{r['title']}”" + (f" by {r['author']}" if r["author"] else "") + (f" ({where})" if where else "") + "."
            if eid:  # a report or book already in Memodr: today's reading is a thought on it
                notes.append(brain.capture(said + (f"\n\n{comment}" if comment else ""), source="reading-deck",
                                           kind="reflection", ref_id=eid, now=now)["entry"]["id"])
            else:  # it comes into Memodr today, as a link
                eid = brain.capture(said + (f"\n\n{comment}" if comment else "") + (f"\n\n{r['url']}" if r["url"] else ""),
                                    source="reading-deck", kind="link", now=now,
                                    meta={"title": r["title"], "author": r["author"], "url": r["url"],
                                          "publication": r["series"]})["entry"]["id"]
                notes.append(eid)
                brain.db.execute("UPDATE entries SET ref_id=? WHERE ref_id IS NULL AND id IN (SELECT json_extract(data,'$.note') "
                                 "FROM events WHERE type='card' AND ref_type='pile' AND ref_id=?)", (eid, pile_id))
                brain.db.execute("UPDATE pile SET entry_id=? WHERE id=?", (eid, pile_id))
            brain.db.execute("UPDATE pile SET status='read', answered_at=? WHERE id=?", (iso(now), pile_id))
            if r["key"].startswith("card:"):  # a book from the deck you came back to: its card is answered too
                brain.db.execute("UPDATE cards SET status='read', answered_at=? WHERE key=? AND status='back'",
                                 (iso(now), r["key"][5:]))
            pts, msg = POINTS["pile_read"], "Read. It's in Memodr today."
        elif action == "shelve":
            brain.db.execute("UPDATE pile SET status='shelved', answered_at=? WHERE id=?", (iso(now), pile_id))
            pts, msg = POINTS["shelve"], "Shelved. Off the pile, and back any time with memodr pile."
        elif action == "back":
            brain.db.execute("UPDATE pile SET status='waiting', answered_at=NULL WHERE id=?", (pile_id,))
            msg = "Back on the pile."
        else:
            msg = "Your comment is kept with it."
        if comment and action != "read":
            notes.append(_pile_note(brain, brain._one("SELECT * FROM pile WHERE id=?", (pile_id,)), comment, now))
            pts += POINTS["comment_more"]
            if action != "comment":
                msg += " Your comment is kept with it."
        brain._event("card", "pile", pile_id, data={"action": "pile_" + action, "points": pts,
                                                    "note": notes[-1] if notes else None}, at=now)
        brain.db.commit()
    return _after(brain, before, now, msg=msg, points=pts, entry_id=eid, pile_id=pile_id, pile=pile(brain, now))


# ── threads: directions and thoughts ───────────────────────────────────────
LENSES = [
    ("the litany", "What's the headline version, the thing everyone already says about it?"),
    ("systemic causes", "What keeps producing it? Name one loop or incentive behind it."),
    ("worldview", "Whose way of seeing makes it look normal, and who would find it strange?"),
    ("myth and metaphor", "What's the story underneath it? Give it a metaphor."),
]
_YEAR = re.compile(r"\b(20[2-9]\d)\b")
_FORECAST = re.compile(r"\b(would|could|might|may|expect|likely|imagine|probably|perhaps|possibly|I think|I suspect)\b", re.I)
_REPORTED = re.compile(r"\b(announced|said|says|according to|reported|stated|pledged|targets?)\b", re.I)
_BY_YEAR = re.compile(r"\b(by|in|until|before|around|beyond)\s+(the\s+)?20\d\d\b")


def _pool(brain, now: datetime) -> list:
    """What's been on your mind lately: recent captures, books and episodes; failing that, your latest writing."""
    rows = brain._q("SELECT * FROM entries WHERE created_at >= ? AND kind NOT IN ('report','capsule') "
                    "AND id NOT IN (SELECT entry_id FROM tags WHERE tag IN ('favourite-books','influences','private','noresurface')) "
                    "ORDER BY created_at DESC LIMIT 20", (iso(now - timedelta(days=60)),))
    if len(rows) < 4:
        rows += brain._q("SELECT * FROM entries WHERE kind IN ('article','book','episode') AND created_at < ? "
                         "ORDER BY created_at DESC LIMIT 8", (iso(now - timedelta(days=60)),))
    return rows


def _years(a: str, b: str) -> int:
    return abs(to_dt(a).year - to_dt(b).year)


def _bridges(brain, pool, now) -> list[dict]:
    idx, out = brain.index(wait=False), []
    if idx is None:
        return []
    for e in pool[:12]:
        best = None
        for i, sc in idx.similar(e["id"], k=40):
            if sc < 0.14:
                break
            o = brain._one("SELECT * FROM entries WHERE id=? AND kind IN ('article','book','report','episode','note')", (i,))
            if o and to_dt(o["created_at"]) <= to_dt(e["created_at"]) - timedelta(days=3 * 365):
                best = o
                break
        if best:
            gap = _years(e["created_at"], best["created_at"])
            a, b = _title(best), _title(e)
            text = random.Random(e["id"]).choice([
                f"“{a}” ({to_dt(best['created_at']).year}) and “{b}” ({_month(e['created_at'])}) are circling the same thing, "
                f"{gap} years apart. What does the newer one know that the older one didn't?",
                f"Put “{b}” next to “{a}”, from {gap} years earlier. What would the earlier one say back?",
            ])
            out.append({"kind": "bridge", "label": f"{gap} years apart", "text": text,
                        "entries": [{"id": best["id"], "title": a, "date": best["created_at"][:10]},
                                    {"id": e["id"], "title": b, "date": e["created_at"][:10]}]})
    return out


def _horizons(brain, now) -> list[dict]:
    out = []
    for r in brain._q("SELECT * FROM entries WHERE kind='report' AND json_extract(meta,'$.horizon') IS NOT NULL"):
        m = json.loads(r["meta"])
        h, made = int(m["horizon"]), to_dt(r["created_at"])
        t, who = _title(r), m.get("publication") or "Its authors"
        if h <= now.year:
            text = (f"“{t}” ({who}, {made.year}) looked {h - made.year} years ahead, to {h}. "
                    f"{h} has {'come and gone' if h < now.year else 'arrived'}. Which of its calls held up, "
                    f"and what did nobody see coming?")
        else:
            text = (f"“{t}” looks ahead to {h}, {h - now.year} years from now. Write one headline from {h} "
                    f"that would surprise its authors.")
        out.append({"kind": "horizon", "label": "Horizon arrived" if h <= now.year else f"Looking to {h}",
                    "text": text, "entries": [{"id": r["id"], "title": t, "date": r["created_at"][:10]}]})
    return out


def _forecasts(brain, now) -> list[dict]:
    out = []
    for r in brain._q("SELECT * FROM entries WHERE kind='article' AND created_at < ?", (iso(now - timedelta(days=365)),)):
        y = to_dt(r["created_at"]).year
        for s in re.split(r"(?<=[.!?])\s+|\n+", r["text"].split("\n\n", 1)[-1]):
            s = s.strip().replace("*", "")
            if (not 60 <= len(s) <= 260 or s[:1] in "#|->![" or "http" in s or "Global Trends" in s or "GT " in s
                    or _REPORTED.search(s)):
                continue
            ys = [int(x) for x in _YEAR.findall(s)]
            if not ys or not any(y < z <= y + 30 for z in ys) or not _BY_YEAR.search(s) or not _FORECAST.search(s):
                continue
            due = max(z for z in ys if z > y)
            said = f"In {_month(r['created_at'])} you wrote: “{s}”"
            text = (f"{said} It's {now.year} now. How did that go?" if due <= now.year else
                    f"{said} {due} is {due - now.year} years off. Would you still write it today?")
            out.append({"kind": "forecast", "label": "Came due" if due <= now.year else "Still open", "text": text,
                        "entries": [{"id": r["id"], "title": _title(r), "date": r["created_at"][:10]}]})
    return out


def _lens(brain, pool, now) -> list[dict]:
    out = []
    for e in pool[:6]:
        lens, q = LENSES[(e["id"] + now.date().toordinal()) % len(LENSES)]
        t = _title(e)
        out.append({"kind": "lens", "label": f"Lens: {lens}",
                    "text": f"Look at “{t}” through one lens only: {lens}. {q}",
                    "entries": [{"id": e["id"], "title": t, "date": e["created_at"][:10]}]})
    return out


def driving_forces(brain) -> list[tuple[str, dict]]:
    """Forces from CSF's Driving Forces decks, read from their headings."""
    out = []
    for r in brain._q("SELECT * FROM entries WHERE json_extract(meta,'$.import_key') IN ('report:csf-df2040','report:csf-df2035')"):
        heads = [h.strip() for h in re.findall(r"^### (.+)$", r["text"], re.M)]
        if "2040" in r["text"][:200]:
            try:
                heads = heads[heads.index("CATEGORISING THE DFS") + 1:heads.index("INTRODUCTION TO THE WORLDBUILDING TOOLKIT")]
            except ValueError:
                heads = []
            heads = [h for h in heads if not h.startswith("WHAT COULD HAPPEN") and len(h.split()) <= 6]
        else:
            heads = [h for h in heads if 5 <= len(h.split()) <= 14]
        for h in dict.fromkeys(heads):
            if h.endswith("-"):
                continue
            out.append((_force_name(h), r))
    return out


_SMALL = {"of", "the", "and", "in", "under", "for", "a", "an", "to", "on", "at", "by"}


def _force_name(h: str) -> str:
    """'MIND THE METROPOLIS' -> 'Mind the Metropolis'; a long statement becomes a sentence."""
    words = h.lower().split()
    if len(words) > 6:
        text = h[:1] + h[1:].lower()
    else:
        text = " ".join(w if i and w in _SMALL else w[:1].upper() + w[1:] if w[:1].isalpha()
                        else w[:2].upper() + w[2:] if w[:1] in "“\"(" else w for i, w in enumerate(words))
        text = text.replace("(un)natural", "(Un)natural")
    return re.sub(r"\bsingapore(an)?", lambda m: "S" + m[0][1:], text)


def _forces(brain, pool, now) -> list[dict]:
    forces = driving_forces(brain)
    if not forces:
        return []
    rng = random.Random(now.date().toordinal())
    partners = [(_title(e), e) for e in pool[:6]]
    partners += [(c["title"], None) for c in brain._q("SELECT title FROM cards WHERE shelf IS NOT NULL ORDER BY id")]
    out = []
    for _ in range(4):
        force, rep = rng.choice(forces)
        name, e = rng.choice(partners) if partners else ("what you're working on", None)
        year = 2040 if "2040" in _title(rep) else 2035
        out.append({"kind": "force", "label": f"Driving Forces {year}",
                    "text": f"Deal yourself a card from CSF's Driving Forces {year}: “{force}”. Lay it next to “{name}”. "
                            f"What happens when the two meet in {year}?",
                    "entries": [{"id": rep["id"], "title": _title(rep), "date": rep["created_at"][:10]}]
                    + ([{"id": e["id"], "title": name, "date": e["created_at"][:10]}] if e else [])})
    return out


def _neighbours(brain, pool, now) -> list[dict]:
    """A book that's been waiting, close to what you've been reading, writing and hearing."""
    idx = brain.index(wait=False)
    if idx is None:
        return []
    idf = idx.idf
    hot = Counter()
    for e in pool:
        hot.update(set(tokens(e["text"][:6000])))
    out = []
    for c in brain._q("SELECT * FROM cards WHERE status IN ('waiting','not_read','back')"):
        words = [w for w in set(tokens(c["title"])) if hot.get(w, 0) >= 2 and w.isalpha() and idf.get(w, 1) >= 3]
        score = sum(idf.get(w, 1) for w in words)
        if score >= 4:
            out.append((score, c, max(words, key=lambda w: idf.get(w, 1))))
    out.sort(key=lambda x: -x[0])
    res = []
    for _, c, w in out[:4]:
        where = "on the shelves at home" if c["shelf"] else "in your Kindle library" if c["origin"] == "kindle" else "in Play Books"
        by = f" by {c['author']}" if c["author"] else ""
        res.append({"kind": "neighbour", "label": "Waiting on the shelf",
                    "text": f"Lately you keep coming back to “{w}”. “{c['title']}”{by} has been waiting {where}. Its turn?",
                    "card_id": c["id"], "entries": []})
    return res


def threads(brain, now: datetime | None = None, n: int = 6) -> list[dict]:
    """Thoughts and directions for today, from across what you've read, written and heard. The same set
    all day; a new one tomorrow."""
    now = now or datetime.now()
    key = f"threads:{now.date().isoformat()}"
    cached = brain.kv_get(key)
    if cached is not None:
        return cached
    with brain.lock:
        pool = _pool(brain, now)
        makers = [lambda: _forecasts(brain, now), lambda: _bridges(brain, pool, now), lambda: _horizons(brain, now),
                  lambda: _forces(brain, pool, now), lambda: _neighbours(brain, pool, now), lambda: _lens(brain, pool, now)]
        rng = random.Random(now.date().toordinal())
        start = now.date().toordinal() % len(makers)
        piles = []
        for make in makers[start:] + makers[:start]:
            pile = make()
            rng.shuffle(pile)
            piles.append(pile)
        out: list[dict] = []
        while len(out) < n and any(piles):
            for pile in piles:
                if pile and len(out) < n:
                    out.append(pile.pop())
        if brain.index(wait=False) is not None:  # still being built: these will do for now, the day's set comes after
            brain.kv_set(key, out)
            brain.db.commit()
    return out
