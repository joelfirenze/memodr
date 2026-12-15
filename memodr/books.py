"""Turn a reading app's library export into one markdown note per book, ready for the importer.

A book enters the brain on the day you last had it open, with how far you got, so it can come
back as "seven years ago this week you were reading ...", and its description links it to what
you write. Books you never opened stay out of the brain; they are listed in the reading index.

Supported exports:
- Google Play Books: the JSON saved from the Play Books web library (source "Google Play Books").
- Kindle, from Amazon's "Request your data" (Kindle): the .zip as sent, or its folder. It has when each
  book was got, every reading session, what Kindle saw finished, star ratings and typed notes, so Kindle
  books come in like Play Books ones. (It keeps that highlights exist, not their words.)
- Kindle, without that export: the text of the library page at read.amazon.com/kindle-library, copied
  whole (Cmd+A, Cmd+C) after scrolling to the end. Titles and authors only, no dates, so those books go
  into the reading index, not into Memodr.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path

from .parse import dfmt

_POS = re.compile(r"GBS\.([A-Z]+)(\d*)")
_OWNED = {"purchased": "Bought", "free": "Added free", "sample": "Downloaded a sample",
          "upload": "Uploaded"}


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone() if s else None


def _slug(s: str, n: int = 60) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:n].rstrip("-") or "untitled"


def html_to_md(s: str | None) -> str:
    """Store descriptions arrive as light HTML; keep the paragraphs and lists, drop the shouting."""
    if not s:
        return ""
    s = re.sub(r"(?i)<br\s*/?>\s*<br\s*/?>", "\n\n", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</?(p|div|ul|ol)\b[^>]*>", "\n\n", s)
    s = re.sub(r"(?i)<li\b[^>]*>", "\n- ", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    # Windows-1252 punctuation that arrived as C1 control codes (\x96 is an en dash)
    s = re.sub(r"[\x80-\x9f]", lambda m: m[0].encode("latin-1").decode("cp1252", "ignore"), s)
    paras = []
    for block in re.split(r"\n\s*\n", s):
        lines = [" ".join(line.split()) for line in block.splitlines() if line.strip()]
        if lines:
            paras.append("\n".join(lines) if all(line.startswith("- ") for line in lines) else " ".join(lines))
    return "\n\n".join(paras)


_SUFFIX = re.compile(r"^(MD|PhD|Ph\.D\.|Jr\.?|Sr\.?|III?|IV)$")


def clean_authors(authors: list[str]) -> list[str]:
    """'Smil, Vaclav;' -> 'Vaclav Smil'; split 'A; B'; drop repeats. Leaves 'Peter Attia, MD' alone."""
    out: list[str] = []
    for raw in authors:
        for a in raw.split(";"):
            a = " ".join(a.split()).strip(" ,")
            parts = [x.strip() for x in a.split(",")]
            if len(parts) == 2 and parts[1] and not _SUFFIX.match(parts[1]):
                names = [f"{parts[1]} {parts[0]}"]
            elif len(parts) >= 4 and len(parts) % 2 == 0 and all(" " not in x for x in parts):
                names = [f"{parts[i + 1]} {parts[i]}" for i in range(0, len(parts), 2)]
            else:
                names = [a]
            out += [n for n in names if n and n not in out]
    return out


def _names(s: str) -> bool:
    words = s.split()
    return 1 < len(words) <= 9 and all(w[0].isupper() or w in ("and", "&") or w.startswith("(") for w in words)


def clean_upload_title(title: str, authors: list[str]) -> tuple[str, list[str]]:
    """Uploaded files carry names like '[Wendy_Brown]_In_the_Ruins__The_Rise.pdf' or
    'The Power of Resilience by Sheffi, Yossi (z-lib.org).pdf'."""
    t = re.sub(r"\.(pdf|epub)$", "", title.strip(), flags=re.I)
    t = re.sub(r"(\s*\((z-lib\.org|\d{4})\)|\s+-)+$", "", t)
    m = re.match(r"\[([^\]]+)\]_?(.*)", t)
    if m and not authors:
        authors, t = [m[1].replace("_", " ")], m[2]
    t = " ".join(t.replace("__", ": ").replace("_ ", ": ").replace("_", " ").split())
    if not authors:
        for m in re.finditer(r" by ", t):
            rest = t[m.end():]
            if _names(rest):
                t, authors = t[:m.start()], [re.sub(r"\s*\((translator|editor|ed\.)\)", "", rest).replace(" and ", "; ")]
                break
    if not authors:
        m = re.match(r"([A-Z][\w.]+(?: [A-Z][\w.]+){1,3}) - (.+)$", t)
        if m:
            authors, t = [m[1]], re.sub(r"(?<=[a-z])-[A-Z][A-Za-z ]+$", "", m[2])
    return t or title, clean_authors(authors)


def progress(position: str | None, pages: int | None) -> dict:
    """Play Books keeps your place as GBS.PA<page> (printed page), GBS.PT<n> (page of flowing text),
    GBS.PP / GBS.PR (front matter). Turn it into a page and, when the length is known, a share."""
    m = _POS.match(position or "")
    if not m:
        return {"page": None, "share": None, "phrase": "opened"}
    kind, n = m[1], int(m[2] or 0)
    if kind in ("PP", "PR") or n <= 1:
        return {"page": n or None, "share": 0.0 if pages else None, "phrase": "in the opening pages"}
    about = "around " if kind == "PT" else ""
    if pages and n >= pages:
        return {"page": n, "share": 1.0, "phrase": f"on the last pages ({about}page {n})"}
    if pages:
        share = n / pages
        return {"page": n, "share": round(share, 2),
                "phrase": f"{about}page {n} of {pages} ({round(share * 100)}%)"}
    return {"page": n, "share": None, "phrase": f"{about}page {n}"}


def depth(share: float | None, page: int | None) -> str:
    """A rough reading of how far you went; the store's page counts include endnotes and index."""
    if share is None:
        return "partway" if (page or 0) >= 20 else "opened"
    if share >= 0.85:
        return "to the end"
    if share >= 0.4:
        return "well into"
    if share >= 0.05:
        return "partway"
    return "opened"


def from_play_books(data: dict) -> list[dict]:
    books = []
    for b in data.get("books", []):
        title, authors = b.get("title") or "", clean_authors(list(b.get("authors") or []))
        if b.get("ownership") == "upload":
            title, authors = clean_upload_title(title, authors)
        p = progress(b.get("position"), b.get("pages"))
        books.append({
            "key": f"gpb:{b['id']}",
            "store": "Google Play Books",
            "source": "play-books",
            "title": title,
            "authors": authors,
            "publisher": b.get("publisher"),
            "year": (b.get("published") or "")[:4] or None,
            "pages": b.get("pages"),
            "description": html_to_md(b.get("description")),
            "categories": list(dict.fromkeys(c for c in b.get("categories") or [] if c))[:4],
            "ownership": b.get("ownership"),
            "acquired": _dt(b.get("acquired")),
            "last_read": _dt(b.get("position_at") or b.get("last_access")) if b.get("in_progress") else None,
            "started": bool(b.get("in_progress")),
            "progress": p,
            "depth": depth(p["share"], p["page"]) if b.get("in_progress") else None,
            "url": f"https://play.google.com/books/reader?id={b['id']}",
        })
    return books


def from_kindle_page(text: str) -> list[dict]:
    """The Kindle library page as copied text: after 'Notes & Highlights', each book is a title line and
    an author line ('Wang, Dan' or 'Blake, Jonathan S.; Gilman, Nils'), with 'SAMPLE' before samples."""
    lines = [line.strip() for line in text.splitlines()]
    if "Notes & Highlights" not in lines:
        raise ValueError("this doesn't look like the Kindle library page (no 'Notes & Highlights')")
    rows = [line for line in lines[lines.index("Notes & Highlights") + 1:] if line]
    books, seen, i = [], set(), 0
    while i + 1 < len(rows):
        sample = rows[i] == "SAMPLE"
        i += sample
        title, who = rows[i], rows[i + 1]
        i += 2
        authors = clean_authors([who])
        if (title, tuple(authors)) in seen:  # Kindle lists some books twice
            continue
        seen.add((title, tuple(authors)))
        books.append({
            "key": f"kindle:{_slug(title, 80)}:{_slug(' '.join(authors), 30)}",
            "store": "Kindle", "source": "kindle", "title": title, "authors": authors,
            "publisher": None, "year": None, "pages": None, "description": "", "categories": [],
            "ownership": "sample" if sample else "kindle", "acquired": None, "last_read": None,
            "started": False, "progress": None, "depth": None, "rank": len(books) + 1,
            "url": None,
        })
    return books


# ── Kindle: Amazon's "Request your data" export ────────────────────────────
_KX = {
    "own": "Digital.Content.Ownership/Digital.Content.Ownership.1.json",
    "authors": "Kindle.UnifiedLibraryIndex/datasets/Kindle.UnifiedLibraryIndex.CustomerAuthorNameRelationship.1.1/"
               "Kindle.UnifiedLibraryIndex.CustomerAuthorNameRelationship.1.1.csv",
    "tags": "Kindle.UnifiedLibraryIndex/datasets/Kindle.UnifiedLibraryIndex.CustomerTags.1.1/"
            "Kindle.UnifiedLibraryIndex.CustomerTags.1.1.csv",
    "sessions": "Kindle.ReadingInsights/datasets/Kindle.reading-insights-sessions_with_adjustments/"
                "Kindle.reading-insights-sessions_with_adjustments.csv",
    "device": "Kindle.Devices.ReadingSession/Kindle.Devices.ReadingSession.csv",
    "done": "Kindle.ReadingInsights/datasets/Kindle.UserUniqueTitlesCompleted/Kindle.UserUniqueTitlesCompleted.csv",
    "sync": "Digital.Content.Whispersync/whispersync.csv",
}
_KOWN = {"Purchase": "purchased", "Sample": "sample", "Rental": "rental", "KindleUnlimited": "kindle unlimited",
         "Prime": "prime reading", "Free": "free"}
_OWNED.update({"rental": "Rented", "kindle unlimited": "Borrowed through Kindle Unlimited",
               "prime reading": "Borrowed through Prime Reading"})


class _Export:
    """A Kindle export as Amazon sends it: the .zip, or the folder it unpacks to."""

    def __init__(self, path: Path):
        import zipfile
        self.path = Path(path)
        self.zip = zipfile.ZipFile(self.path) if self.path.is_file() else None
        self.names = self.zip.namelist() if self.zip else []

    def text(self, rel: str) -> str | None:
        if self.zip:  # as sent, or inside one wrapping folder
            name = next((n for n in self.names if n == rel or n.endswith("/" + rel)), None)
            return self.zip.read(name).decode("utf-8-sig") if name else None
        p = next((q for q in (self.path / rel, *self.path.glob(f"*/{rel}")) if q.exists()), None)
        return p.read_text(encoding="utf-8-sig") if p else None

    def rows(self, rel: str) -> list[dict]:
        import csv
        import io
        t = self.text(rel)
        return list(csv.DictReader(io.StringIO(t))) if t else []


def is_kindle_export(path: Path) -> bool:
    try:
        return _Export(path).text(_KX["own"]) is not None
    except Exception:
        return False


def _na(v: str | None) -> str:
    return "" if v in (None, "", "Not Available", "Not Applicable") else v


def _when(s: str | None) -> datetime | None:
    try:
        return _dt(s) if s and s[:1].isdigit() else None
    except ValueError:
        return None


def _hours(ms: float) -> str:
    m = round(ms / 60000)
    if m < 60:
        return f"{max(m, 1)} min"
    h, m = divmod(m, 60)
    return f"{h} h {m} min" if m and h < 10 else f"{h + (m >= 30)} hours" if h >= 10 else f"{h} h"


def from_kindle_export(path: Path) -> list[dict]:
    """Every Kindle book you own or opened: when you got it, the days you read it, how long, whether Kindle
    saw you finish it, your star rating and the notes you typed. (Amazon's export leaves out the words of
    your highlights, only that they exist.)"""
    ex = _Export(path)
    own = json.loads(ex.text(_KX["own"]) or "[]")
    authors: dict[str, list[str]] = {}
    for r in ex.rows(_KX["authors"]):
        if _na(r.get("Author Name")):
            authors.setdefault(r["ASIN"], []).append(r["Author Name"])
    finished_tag, stars = set(), {}
    for r in ex.rows(_KX["tags"]):
        if r.get("Tag Source Group") == "progress" and r.get("Tag Name") == "Finished":
            finished_tag.add(r["ASIN"])
        m = re.match(r"(\d) Star", r.get("Tag Name") or "")
        if m and r.get("Tag Source Group") == "review":
            stars[r["ASIN"]] = int(m[1])
    done: dict[str, datetime] = {}
    for r in ex.rows(_KX["done"]):
        asin, _, rest = (r.get("asin_date_and_content_type") or "").partition("_")
        d = _when(rest[:10] + "T12:00:00")
        if asin and d and (asin not in done or d > done[asin]):
            done[asin] = d
    # reading sessions come in two logs that overlap: Reading Insights (2018 on) and the devices' own.
    # Reading time comes from whichever has more for the book; the days read, from both.
    logs: list[dict[str, list[tuple[datetime, datetime, float]]]] = [{}, {}]
    for i, (rel, a_, b_, ms_) in enumerate([(_KX["sessions"], "start_time", "end_time", "total_reading_milliseconds"),
                                            (_KX["device"], "start_timestamp", "end_timestamp", "total_reading_millis")]):
        for r in ex.rows(rel):
            a, b = _when(r.get(a_)), _when(r.get(b_))
            if a and b:
                logs[i].setdefault(r["ASIN"], []).append((a, b, float(r.get(ms_) or 0)))
    notes: dict[str, list[tuple[datetime | None, str]]] = {}
    highlights: dict[str, int] = {}
    for r in ex.rows(_KX["sync"]):
        if r.get("Is Deleted") == "Yes":
            continue
        if r.get("Annotation Type") == "kindle.highlight":
            highlights[r["ASIN"]] = highlights.get(r["ASIN"], 0) + 1
        if r.get("Annotation Type") == "kindle.note" and _na(r.get("Note")):
            notes.setdefault(r["ASIN"], []).append((_when(r.get("Creation Date")), r["Note"].strip()))

    books, seen = [], set()
    for o in own:
        res, right = o.get("resource") or {}, (o.get("rights") or [{}])[0]
        origin = (right.get("origin") or {}).get("originType")
        asin = res.get("ASIN")
        if res.get("resourceType") not in ("KindleEBook", "KindleEBookSample") or origin in ("KindleDictionary", "KindleUserGuide"):
            continue
        if not asin or asin in seen:
            continue
        seen.add(asin)
        ss = sorted(logs[0].get(asin, []) + logs[1].get(asin, []))
        ms = max(sum(s[2] for s in log.get(asin, [])) for log in logs)
        days = sorted({s[0].date() for s in ss})
        fin = done.get(asin) or (ss[-1][1] if asin in finished_tag and ss else None)
        noted = [d for d, _ in notes.get(asin, []) if d]
        last = max(filter(None, [ss[-1][1] if ss else None, done.get(asin), *noted]), default=None)
        started = bool(ss) or asin in done or bool(noted)
        if asin in done or asin in finished_tag:
            dp, phrase = "to the end", "finished" + (f" on {dfmt(fin, '%-d %B %Y')}" if fin else "")
        elif ms >= 4 * 3600_000:
            dp, phrase = "well into", "not marked finished"
        elif ms >= 20 * 60_000:
            dp, phrase = "partway", "partway"
        else:
            dp, phrase = "opened", "opened"
        if ss:
            span = (f"on {len(days)} days between {dfmt(days[0], '%-d %B %Y')} and {dfmt(days[-1], '%-d %B %Y')}"
                    if len(days) > 1 else f"on {dfmt(days[0], '%-d %B %Y')}")
            time_line = f"Read for {_hours(ms)} {span}."
        else:
            time_line = ""
        title = _na(res.get("Product Name")) or asin
        books.append({
            "key": f"kindle:{asin}", "store": "Kindle", "source": "kindle-export", "asin": asin,
            "title": title, "authors": clean_authors(authors.get(asin, [])),
            "publisher": None, "year": None, "pages": None, "description": "", "categories": [],
            "ownership": "sample" if res.get("resourceType") == "KindleEBookSample" else _KOWN.get(origin, "purchased"),
            "acquired": _when(right.get("acquiredDate")),
            "last_read": last if started else None, "started": started,
            "progress": {"page": None, "share": 1.0 if dp == "to the end" else None, "phrase": phrase},
            "depth": dp if started else None,
            "reading_ms": round(ms), "reading_days": len(days),
            "first_read": days[0].isoformat() if days else None,
            "finished": fin.date().isoformat() if fin else None,
            "stars": stars.get(asin), "highlights": highlights.get(asin, 0),
            "notes": sorted(notes.get(asin, []), key=lambda n: n[0] or datetime.min.astimezone()),
            "time_line": time_line,
            "url": f"https://read.amazon.com/?asin={asin}",
        })
    return books


def load_export(path: Path) -> list[dict]:
    if is_kindle_export(path):
        return from_kindle_export(path)
    text = Path(path).read_text(encoding="utf-8")
    if "Notes & Highlights" in text and "Kindle" in text:
        return from_kindle_page(text)
    data = json.loads(text)
    if isinstance(data, dict) and data.get("source") == "Google Play Books":
        return from_play_books(data)
    raise ValueError(f"{Path(path).name}: not an export Memodr knows how to read yet")


def _same_book(b: dict) -> str:
    """Match a book across stores: main title (before any subtitle) and first author's surname."""
    main = re.split(r"[:(]", b["title"])[0]
    surname = b["authors"][0].split()[-1] if b["authors"] else ""
    return re.sub(r"[^a-z0-9]+", "", (main + surname).lower())


def note(book: dict) -> tuple[str, str]:
    """(file name, markdown) for a book you've started."""
    when, got = book["last_read"], book.get("acquired")
    byline = " · ".join(filter(None, [
        ", ".join(book["authors"]),
        ", ".join(filter(None, [book.get("publisher"), book.get("year")])),
        f"{book['pages']} pages" if book.get("pages") else None]))
    if book.get("source") == "kindle-export":
        reading = " ".join(filter(None, [
            f"Last read on {dfmt(when, '%A %-d %B %Y')}.",
            f"Finished on {dfmt(datetime.fromisoformat(book['finished']), '%-d %B %Y')}." if book.get("finished")
            else "Finished." if book["depth"] == "to the end" else None,
            book.get("time_line")]))
    else:
        reading = f"Last opened on {dfmt(when, '%A %-d %B %Y')}, {book['progress']['phrase']}."
    if got and got.date() != when.date():
        reading += f" {_OWNED.get(book['ownership'], 'Added')} on {dfmt(got, '%-d %B %Y')} in {book['store']}."
    else:
        reading += f" {_OWNED.get(book['ownership'], 'Added')} that day in {book['store']}."
    front = {
        "title": book["title"],
        "author": ", ".join(book["authors"]) or None,
        "date": when.isoformat(timespec="seconds"),
        "acquired": got.date().isoformat() if got else None,
        "url": book["url"],
        "store": book["store"],
        "source": book["source"],
        "ownership": book["ownership"],
        "publisher": book.get("publisher"),
        "year": book.get("year"),
        "pages": book.get("pages"),
        "reached": book["progress"]["phrase"],
        "share_read": book["progress"]["share"],
        "asin": book.get("asin"),
        "reading_minutes": round(book["reading_ms"] / 60000) if book.get("reading_ms") else None,
        "reading_days": book.get("reading_days") or None,
        "first_read": book.get("first_read"),
        "finished": book.get("finished"),
        "stars": book.get("stars"),
        "highlights": book.get("highlights") or None,
        "depth": book["depth"],
        "categories": book["categories"] or None,
        "import_key": book["key"],
        "tags": ["books"],
    }
    head = "\n".join(f"{k}: {v if k in ('date', 'url') else json.dumps(v, ensure_ascii=False)}"
                     for k, v in front.items() if v is not None)
    extra = []
    if book.get("stars"):
        extra.append(f"You gave it {book['stars']} star{'s' if book['stars'] != 1 else ''}.")
    if book.get("highlights"):
        n = book["highlights"]
        extra.append(f"You made {n} highlight{'s' if n != 1 else ''} (Amazon's export keeps that they exist, not their words).")
    body = [f"# {book['title']}", f"*{byline}*" if byline else "", reading, " ".join(extra)]
    if book.get("notes"):
        body += ["## Your notes", "\n".join(f"- {t}" + (f" *({dfmt(d, '%-d %B %Y')})*" if d else "") for d, t in book["notes"])]
    if book.get("description"):
        body += ["## About the book", book["description"]]
    md = f"---\n{head}\n---\n" + "\n\n".join(b for b in body if b) + "\n"
    return f"{when:%Y-%m-%d}-{_slug(book['title'])}.md", md


def write_notes(books: list[dict], folder: Path) -> list[Path]:
    """Write a note for every started book; returns the paths written."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for b in books:
        if not (b["started"] and b["last_read"]):
            continue
        name, md = note(b)
        path = folder / name
        path.write_text(md, encoding="utf-8")
        paths.append(path)
    return paths


def index(books: list[dict], notes_dir: str = "books") -> str:
    """The reading index: started books by how far you got, then each store's shelves."""
    started = sorted((b for b in books if b["started"] and b["last_read"]), key=lambda b: b["last_read"], reverse=True)
    rest = [b for b in books if not (b["started"] and b["last_read"])]
    play = [b for b in books if b["store"] == "Google Play Books"]
    kindle = [b for b in books if b["store"] == "Kindle"]
    exported = [b for b in kindle if b["source"] == "kindle-export"]
    in_play = {_same_book(b) for b in play}

    def line(b: dict, linked: bool) -> str:
        who = f", {', '.join(b['authors'])}" if b["authors"] else ""
        if linked:
            name, _ = note(b)
            return f"- {b['last_read']:%Y-%m-%d} · [{b['title']}]({notes_dir}/{name}){who} · {b['progress']['phrase']}"
        got = f"{b['acquired']:%Y-%m-%d} · " if b.get("acquired") else ""
        also = " · also in Play Books" if b["store"] == "Kindle" and _same_book(b) in in_play else ""
        return f"- {got}{b['title']}{who}{also}"

    out = ["# Reading", ""]
    if play:
        out += [f"**Google Play Books:** {len(play)} books, {sum(b['store'] == 'Google Play Books' for b in started)} of them opened and read at least a little. "
                "Those are in Memodr, each on the day you last had it open. Play Books never marked any as "
                "finished, so how far you got comes from the page it kept your place at. Store page counts "
                "include notes and index, so a book read to its last chapter can show 70–85%.", ""]
    if exported:
        opened = [b for b in exported if b["started"]]
        n_fin = sum(b["depth"] == "to the end" for b in opened)
        out += [f"**Kindle:** {len(exported)} books and samples from Amazon's Kindle data export, {len(opened)} of them "
                f"opened. Those are in Memodr, each on the day you last read it, with when you got it, how long you "
                f"read and on how many days. {n_fin} are finished: Kindle marked them, or you did. The rest are "
                "sorted by reading time, which is rough: four hours or more is \"well into\", twenty minutes or more "
                "\"partway\".", ""]
    elif kindle:
        n_samples = sum(b["ownership"] == "sample" for b in kindle)
        out += [f"**Kindle:** {len(kindle) - n_samples} books and {n_samples} samples, most recent first. Kindle's "
                "library page gives titles and authors but not when you read them or how far you got, so these "
                "are not in Memodr yet. Your Kindle reading history from Amazon (Request your data → Kindle) "
                "has the dates.", ""]
    for d, label in (("to the end", "Read to the end, or nearly"), ("well into", "Well into"),
                     ("partway", "Partway"), ("opened", "Opened")):
        group = [b for b in started if b["depth"] == d]
        if group:
            out += [f"## {label} ({len(group)})", "", *[line(b, True) for b in group], ""]
    shelves = [("Google Play Books", "purchased", "Play Books: bought, not opened", True),
               ("Google Play Books", "free", "Play Books: free, not opened", True),
               ("Google Play Books", "sample", "Play Books: samples, not opened", True),
               ("Google Play Books", "upload", "Play Books: uploaded, not opened", True),
               ("Kindle", "kindle", "Kindle library", False),
               ("Kindle", "purchased", "Kindle: bought, not opened", True),
               ("Kindle", "rental", "Kindle: rented, not opened", True),
               ("Kindle", "kindle unlimited", "Kindle: borrowed, not opened", True),
               ("Kindle", "sample", "Kindle samples", True)]
    for store, own, label, folded in shelves:
        group = [b for b in rest if b["store"] == store and b["ownership"] == own]
        if store == "Kindle" and own == "kindle":
            group.sort(key=lambda b: b["rank"])
        else:
            group.sort(key=lambda b: b["acquired"].isoformat() if b.get("acquired") else "", reverse=True)
        if group:
            body = [line(b, False) for b in group]
            out += [f"## {label} ({len(group)})", "",
                    *(["<details><summary>Show the list</summary>", "", *body, "", "</details>"] if folded else body), ""]
    return "\n".join(out)
