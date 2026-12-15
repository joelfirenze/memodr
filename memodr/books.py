"""Turn a reading app's library export into one markdown note per book, ready for the importer.

A book enters the brain on the day you last had it open, with how far you got, so it can come
back as "seven years ago this week you were reading ...", and its description links it to what
you write. Books you never opened stay out of the brain; they are listed in the reading index.

Supported exports:
- Google Play Books: the JSON saved from the Play Books web library (source "Google Play Books").
- Kindle: the text of the library page at read.amazon.com/kindle-library, copied whole (Cmd+A, Cmd+C)
  after scrolling to the end. It lists titles and authors in "Recent" order but no dates or progress,
  so Kindle books go into the reading index, not into Memodr, until dated reading history arrives.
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


def load_export(path: Path) -> list[dict]:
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
        "depth": book["depth"],
        "categories": book["categories"] or None,
        "import_key": book["key"],
        "tags": ["books"],
    }
    head = "\n".join(f"{k}: {v if k in ('date', 'url') else json.dumps(v, ensure_ascii=False)}"
                     for k, v in front.items() if v is not None)
    body = [f"# {book['title']}", f"*{byline}*" if byline else "", reading]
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
        out += [f"**Google Play Books:** {len(play)} books, {len(started)} of them opened and read at least a little. "
                "Those are in Memodr, each on the day you last had it open. Play Books never marked any as "
                "finished, so how far you got comes from the page it kept your place at. Store page counts "
                "include notes and index, so a book read to its last chapter can show 70–85%.", ""]
    if kindle:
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
               ("Kindle", "sample", "Kindle samples", True)]
    for store, own, label, folded in shelves:
        group = [b for b in rest if b["store"] == store and b["ownership"] == own]
        if store == "Kindle":
            group.sort(key=lambda b: b["rank"])
        else:
            group.sort(key=lambda b: b["acquired"].isoformat() if b.get("acquired") else "", reverse=True)
        if group:
            body = [line(b, False) for b in group]
            out += [f"## {label} ({len(group)})", "",
                    *(["<details><summary>Show the list</summary>", "", *body, "", "</details>"] if folded else body), ""]
    return "\n".join(out)
