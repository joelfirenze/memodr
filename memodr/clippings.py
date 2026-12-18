"""Clippings: web pages you saved (File > Save As in a browser), brought in from wherever they are.

Nothing is copied: Memodr reads each page where it sits and keeps its own copy of the text. A saved
page is mostly menus, share buttons and adverts around the article, so this looks for the article
itself: the page's structured data (most news sites carry the full text there), else its <article>
element, else the page's text with the obvious clutter taken out. It also reads the headline,
publication, author, the date it was published and the address it came from.

The entry goes on the day you saved the page (the file's date), when that's believable: this is your
reading history. The publication date is kept alongside it.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

from .brain import Brain

SUFFIXES = {".html", ".htm"}
BUNDLE = re.compile(r"\.(app|photoslibrary|bundle|framework|pkg|key|pages|numbers|git|venv|lproj|scriv)$|^(image|images|file|files|assets)$", re.I)
GENERIC = re.compile(r"^(save results|preview|saved_resource|untitled|document|print|index|home)?$", re.I)
SKIP_DIR = re.compile(r"([ _]files|\.resources)$|^\.|^(Library|node_modules|Applications)$")  # a page's pictures and parts
SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "button",
             "select", "template", "iframe", "figure"}
BLOCKS = {"p", "div", "li", "br", "tr", "blockquote", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6"}
JUNK = re.compile(r"^(advertisement|supported by|image|credit|share|share this|skip to (main )?content|skip to site index|"
                  r"log in|subscribe|sign up|sections|search|continue reading.*|read more|related|order reprints.*|"
                  r"today.s paper|newsletter|follow us|listen to this article|\d+ min read|credit\b.*|image\s*credit.*|"
                  r"photo:.*|advertisement - scroll to continue|html content|elements|text size|tweet|rmenu|more|menu|"
                  r"close|print|email|comments?|\d+ comments?|follow( us)?( on \w+)?:?|share (on|this|via) .*|subscribe (to|for|now)\b.*|"
                  r"sign in.*|you (might|may) also like.*|recommended( for you)?|most (popular|read|viewed).*|top stories.*|"
                  r"trending( now)?|related (articles|stories|posts).*|advertisement.*|edited by .*|\d+ of \d+)$", re.I)
DATE_KEYS = ("article:published_time", "og:article:published_time", "article.published", "datepublished", "pdate",
             "ptime", "pubdate", "publishdate", "publish-date", "date", "dc.date", "dc.date.issued",
             "citation_publication_date", "parsely-pub-date", "sailthru.date", "cxenseparse:recs:publishtime")


LD_RE = re.compile(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", re.I | re.S)
BULK_RE = re.compile(r"<(script|style|svg|noscript|template)\b[^>]*>.*?</\1\s*>", re.I | re.S)
DATA_URI = re.compile(r"[\"']data:[^\"']{200,}[\"']")


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.title, self.canonical, self.saved_from = {}, "", "", ""
        self.ld: list[str] = []
        self.text: list[str] = []
        self.articles: list[list[str]] = []
        self._skip = self._art = 0
        self._in_title = self._in_ld = False

    def handle_comment(self, data):
        m = re.search(r"saved from url=\(\d+\)(\S+)", data)
        if m and not self.saved_from:
            self.saved_from = m.group(1)

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            k = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if k and a.get("content") and k not in self.meta:
                self.meta[k] = a["content"].strip()
            return
        if tag == "link" and "canonical" in a.get("rel", "").lower() and a.get("href"):
            self.canonical = self.canonical or a["href"]
            return
        if tag == "title":
            self._in_title = True
        elif tag == "script" and "ld+json" in a.get("type", "").lower():
            self._in_ld = True
            self.ld.append("")
        if tag in SKIP_TAGS:
            self._skip += 1
        if tag == "article":
            if not self._art:
                self.articles.append([])
            self._art += 1
        if tag in BLOCKS:
            self._put("\n")
        if tag in ("h1", "h2", "h3"):
            self._put("# " if tag == "h1" else "## ")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag == "script":
            self._in_ld = False
        if tag in SKIP_TAGS and self._skip:
            self._skip -= 1
        if tag == "article" and self._art:
            self._art -= 1
        if tag in BLOCKS:
            self._put("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif self._in_ld:
            self.ld[-1] += data
        elif not self._skip:
            self._put(data)

    def _put(self, s):
        self.text.append(s)
        if self._art:
            self.articles[-1].append(s)


def _clean(parts: list[str]) -> str:
    lines, out = re.sub(r"[ \t\r\f\v\xa0]+", " ", "".join(parts)).split("\n"), []
    for ln in (x.strip() for x in lines):
        if not ln.strip("# ") or JUNK.match(ln.lstrip("# ")) or (out and out[-1] == ln):
            continue
        out.append(ln)
    return "\n\n".join(out)


MD_LINK = re.compile(r"\[([^\]]*)\]\((?:[^()\s]|\([^()]*\))*(?:\s+\"[^\"]*\")?\)")
EMPH = re.compile(r"(?<!\w)[_*]+(?=\S)|(?<=\S)[_*]+(?!\w)")
WORD = re.compile(r"[^\W\d_]{2,}")
PUBLICATIONS = {"nytimes": "The New York Times", "new york times": "The New York Times",
                "the new york times": "The New York Times", "ft": "Financial Times", "aeon essays": "Aeon",
                "aeon ideas": "Aeon", "wired": "WIRED", "salon": "Salon", "theguardian": "The Guardian",
                "guardian": "The Guardian", "ted": "TED", "wsj": "The Wall Street Journal",
                "the wall street journal": "The Wall Street Journal", "washingtonpost": "The Washington Post",
                "economist": "The Economist", "bbc": "BBC News", "straitstimes": "The Straits Times"}


def _norm(x: str) -> str:
    return re.sub(r"[\W_]+", "", x.lower())


def _publication(pub: str) -> str:
    """One name per publication: "NYTimes.com" and "The New York Times" are the same paper."""
    p = re.sub(r"^www\.|\.com$", "", (pub or "").strip(), flags=re.I)
    return PUBLICATIONS.get(p.lower(), p)


def _tidy(body: str, titles: list[str], trim: bool = True) -> str:
    """The article without what was around it on the page: menus and link lists, share and follow
    buttons, the headline again. With trim, everything before the first real paragraph and after the
    last (twelve words or more) goes too: on a saved page that's the site's furniture."""
    heads = {_norm(t) for t in titles if t}
    out: list[str] = []
    for ln in body.split("\n"):
        t = ln.strip()
        if t and MD_LINK.search(t):
            linked = " ".join(m.group(1) for m in MD_LINK.finditer(t))
            if len(WORD.findall(MD_LINK.sub(" ", t))) < 3 and len(WORD.findall(linked)) < 6:  # a menu or link list
                continue
            t = MD_LINK.sub(lambda m: m.group(1), t)
        t = EMPH.sub("", t).strip()
        bare = re.sub(r"^[#>*+\-\s]+", "", t).strip()
        if t and (JUNK.match(bare) or _norm(bare) in heads or not re.search(r"[^\W_]", bare)):
            continue
        if t or (out and out[-1]):
            out.append(t)
    if trim:  # only where the paragraphs are most of it: a list or a table is all short lines
        real = [i for i, t in enumerate(out) if len(WORD.findall(t)) >= 12]
        if real and sum(len(out[i]) for i in real) >= 0.5 * sum(map(len, out)):
            out = out[real[0]:real[-1] + 1]
    return "\n".join(out).strip()


def _split_pub(title: str) -> tuple[str, str]:
    """"Why X | Opinion | WIRED" -> ("Why X", "WIRED"): a short name after the last dash or bar is the publication."""
    m = re.match(r"(.{4,}?)\s+[-|–—]\s+([^-|–—]{2,40})$", title)
    if not m or len(m.group(2).split()) > 4 or m.group(2).rstrip().endswith((".", "?", "!")):
        return title, ""
    rest, pub = m.group(1), m.group(2).strip()
    m2 = re.match(r"(.{4,}?)\s+[-|–—]\s+(\w+)$", rest)  # a section before it: "| Opinion |"
    return (m2.group(1) if m2 else rest), pub


def _title(title: str, body: str, url: str = "") -> str:
    """A usable headline: no "Clip:" prefix or address stuck on the end, and not two letters long."""
    t = re.sub(r"^clip:\s*", "", title.strip(), flags=re.I)
    t = re.sub(r"\s*[-–—|:]?\s*https?://\S+$", "", t).strip()
    if len(t) >= 4 and not t.lower().startswith(("http", "www.")):
        return t
    head = next((ln.lstrip("# ").strip() for ln in body.split("\n") if ln.startswith("#") and 4 <= len(ln.lstrip("# ")) <= 200), "")
    if head:
        return head
    addr = t if t.lower().startswith(("http", "www.")) else url
    if addr:
        last = [x for x in re.sub(r"[?#].*$", "", addr).rstrip("/").split("/") if x][-1]
        words = re.sub(r"\.\w{2,5}$", "", last).replace("-", " ").replace("_", " ").strip()
        return words[:1].upper() + words[1:] if len(words) >= 4 else addr
    return t or title


def _ld_items(blobs: list[str]) -> list[dict]:
    items = []
    for b in blobs:
        try:
            d = json.loads(b.strip())
        except ValueError:
            continue
        stack = d if isinstance(d, list) else [d]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                items.append(x)
                stack.extend(v for v in (x.get("@graph"), x.get("mainEntity")) if v)
            elif isinstance(x, list):
                stack.extend(x)
    return [i for i in items if any(k in i for k in ("headline", "articleBody", "datePublished"))]


def _name(v) -> str:
    if isinstance(v, list):
        return ", ".join(filter(None, (_name(x) for x in v[:4])))
    if isinstance(v, dict):
        return str(v.get("name") or "")
    return str(v or "")


def _date(v: str | None) -> datetime | None:
    v = (v or "").strip()
    if not v:
        return None
    m = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T?(\d\d)(\d\d)(\d\d)?)?(Z?)", v)  # 20190824, Evernote's 20130823T095202Z
    if m:
        y, mo, d, h, mi, sec, z = m.groups()
        v = f"{y}-{mo}-{d}" + (f"T{h}:{mi}:{sec or '00'}" if h else "") + ("+00:00" if z and h else "")
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00").replace(" ", "T", 1)[:25])
    except ValueError:
        m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", v)
        if not m:
            return None
        dt = datetime(*map(int, m.groups()))
    if dt.tzinfo:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt if 1990 <= dt.year <= datetime.now().year else None


def _decode(raw: bytes) -> str:
    m = re.search(rb"charset=[\"']?([\w-]+)", raw[:4000], re.I)
    for enc in ([m.group(1).decode()] if m else []) + ["utf-8"]:
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("cp1252", errors="replace")


MAX_BODY = 200_000  # characters: a long report's worth; past that a page is mostly tables or leftovers


def _trim(body: str) -> str:
    return body if len(body) <= MAX_BODY else body[:MAX_BODY].rsplit("\n", 1)[0] + "\n\n[…the rest was left out]"


def _unarchive(raw: bytes) -> tuple[str, str, datetime | None]:
    """A page saved as a web archive (Chrome's "Webpage, single file") is an email-style bundle: the page
    sits inside it, encoded. Returns the page, the address it was saved from and the day, or the raw page."""
    if b"multipart/related" not in raw[:3000]:
        return _decode(raw), "", None
    import email
    from email.utils import parsedate_to_datetime
    msg = email.message_from_bytes(raw)
    part = next((x for x in msg.walk() if x.get_content_type() == "text/html"), None)
    data = part.get_payload(decode=True) if part else None
    if not data:
        return _decode(raw), "", None
    try:
        html = data.decode(part.get_content_charset() or "utf-8")
    except (LookupError, UnicodeDecodeError):
        html = _decode(data)
    try:
        day = parsedate_to_datetime(msg["Date"]) if msg["Date"] else None
        if day:  # "-0000" comes back without a zone, and it means UTC
            day = (day if day.tzinfo else day.replace(tzinfo=timezone.utc)).astimezone().replace(tzinfo=None)
    except (TypeError, ValueError):
        day = None
    return html, str(msg["Snapshot-Content-Location"] or msg["Content-Location"] or ""), day


def read_page(path: Path) -> dict:
    """What a saved page holds: title, body, publication, author, published, url, saved."""
    html, archived_from, archived_on = _unarchive(path.read_bytes())
    lds = LD_RE.findall(html)  # keep the structured data, then drop every script, style and inline picture: saved pages
    html = BULK_RE.sub(" ", html)  # carry megabytes of them, and reading past them is most of the time
    html = DATA_URI.sub('""', html)
    p = _Page()
    p.feed(html)
    p.close()
    meta, ld = p.meta, _ld_items(lds + p.ld)
    art = next((i for i in ld if len(str(i.get("articleBody") or "")) > 400), None)
    if art:
        body = "\n\n".join(x.strip() for x in str(art["articleBody"]).split("\n") if x.strip())
    else:
        longest = max(p.articles, key=lambda a: len("".join(a)), default=[])
        body = _clean(longest) if len("".join(longest)) > 800 else _clean(p.text)
    first = ld[0] if ld else {}
    page_title = re.sub(r"\s+", " ", p.title).strip()
    pub = meta.get("og:site_name") or _name(first.get("publisher"))
    m = re.match(r"(.+?)\s+[-|–—]\s+([^-|–—]{2,40})$", page_title)
    if not pub and m:
        pub = m.group(2).strip()
    title = meta.get("og:title") or str(first.get("headline") or "") or (m.group(1) if m else page_title) or path.stem
    title = re.sub(r"\s+[-|–—]\s+" + re.escape(pub) + r"$", "", title.strip()) if pub else title.strip()
    if GENERIC.match(title):  # Factiva's "Save Results", "Preview": the first heading says what it is
        title = next((ln[2:].strip() for ln in body.split("\n") if ln.startswith("# ") and len(ln) > 4), path.stem)
    author = meta.get("author") or meta.get("byl", "").removeprefix("By ") or _name(first.get("author"))
    if author.startswith("http"):
        author = ""
    published = _date(str(first.get("datePublished") or "")) or next(
        (d for d in (_date(meta.get(k)) for k in DATE_KEYS) if d), None)
    url = p.canonical or meta.get("og:url") or p.saved_from or archived_from
    saved = archived_on or datetime.fromtimestamp(path.stat().st_mtime)
    if meta.get("application", "").lower() == "evernote":  # a note exported from Evernote: its file date is the export day
        title = meta.get("title") or title
        url = meta.get("source-url", "")
        saved = _date(meta.get("created")) or saved
        published = None
    own = meta.get("application", "").lower() == "evernote" and not url  # typed into Evernote, not clipped
    if not pub:
        title, pub = _split_pub(title)
    title = _title(title, body, url)
    if not art:
        body = _tidy(body, [title, page_title, meta.get("title", "")], trim=not own)
    pub = _publication(pub)
    return {"own": own, "source": "evernote" if meta.get("application", "").lower() == "evernote" else "clippings","title": title[:300], "body": _trim(body), "publication": pub[:80], "author": author[:120],
            "published": published, "url": url if url.startswith("http") else "",
            "saved": saved}


IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
NAV_LINK = re.compile(r"^[-*+]?\s*\[[^\]]{1,40}\]\([^)]*\)$")
EMPTY_LINK = re.compile(r"\[\s*\]\([^)]*\)")
SHARE = re.compile(r"^\W*\[?(tweet|share|email|pin|print|facebook|twitter|linkedin|reddit|comments?)\b.*", re.I)


def read_markdown_clip(path: Path) -> dict:
    """An article saved as markdown (Evernote notebooks turned into .md files): no front matter, just the page.
    The file's date is the day it was clipped; the title is its first heading."""
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = [ln.rstrip() for ln in IMAGE.sub("", text).replace("\u00a0", " ").split("\n")]
    title = next((ln.lstrip("# ").strip() for ln in lines if ln.strip()), path.stem.replace("_", " "))
    norm = lambda x: re.sub(r"[\W_]+", "", x.lower())  # noqa: E731
    out, heads = [], {norm(title), norm(re.sub(r"\s+[-|–—]\s+[^-|–—]{2,40}$", "", title))}
    for ln in lines:
        t = EMPTY_LINK.sub("", ln).strip()
        if "|" in t:  # a table row (or a layout table's leftovers): keep what's in the cells
            t = " ".join(c.strip() for c in re.split(r"(?<!\\)\|", t) if c.strip(" -:=+*_"))
        t = re.sub(r"[ \t]{2,}", " ", t)
        if not re.search(r"\w", t) or NAV_LINK.match(t):  # a menu item: "- [Sport](http://...)"
            if ln.strip():  # a table's border or an empty row: leaves no gap
                continue
            t = ""
        bare = re.sub(r"[#*_|\s]+", " ", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)).strip()
        if not t:
            if out and out[-1]:
                out.append("")
            continue
        if JUNK.match(bare) or SHARE.match(bare) or norm(bare) in heads or (out and out[-1] == t):
            continue
        out.append(t)
    full = title
    title, pub = _split_pub(title)
    body = re.sub(r"\\([-!().#*_\[\]{}+`>|\\])", r"\1", "\n".join(out).strip())  # markdown escapes: Ta\-Nehisi
    title = _title(title, body)
    body = _tidy(body, [title, full])
    return {"title": title[:300], "body": _trim(body), "publication": _publication(pub)[:80],
            "author": "", "published": None, "url": "",
            "saved": datetime.fromtimestamp(path.stat().st_mtime)}


def pages(folder: Path, markdown: bool = False) -> list[Path]:
    """Saved pages under a folder, leaving out each page's own folder of pictures and parts.
    markdown: also .md files (an Evernote notebook turned into markdown)."""
    want = SUFFIXES | ({".md"} if markdown else set())
    out = []
    for root, dirs, files in os.walk(folder):  # prune as it goes: a page's picture folder can hold thousands of files
        dirs[:] = [d for d in dirs if not SKIP_DIR.search(d) and not BUNDLE.search(d)]
        out += [Path(root, f) for f in files if Path(f).suffix.lower() in want and not f.startswith(".")]
    return sorted(out)


def _same(title: str, day: str) -> str:
    return day + re.sub(r"[\W_]+", "", title.lower())[:40]


def _twin(same: set, title: str, when: datetime) -> bool:
    """The same article saved twice (HTML and markdown exports of one note can be days apart)."""
    return any(_same(title, (when + timedelta(days=d)).date().isoformat()) in same for d in range(-3, 4))


def remove_twins(brain: Brain, dry_run: bool = False) -> int:
    """Notes brought in twice from Evernote (as HTML and as markdown, a few days apart): keep the HTML
    copy, which has the address, and drop the markdown one, unless you've already done something with it."""
    groups: dict[str, list] = {}
    for r in brain._q("SELECT id, created_at, meta FROM entries WHERE source='evernote'"):
        m = json.loads(r["meta"] or "{}")
        groups.setdefault(_norm(m.get("title", ""))[:40], []).append(
            (r["id"], datetime.fromisoformat(r["created_at"][:19]), str(m.get("path", "")).endswith(".md")))
    touched = {r[0] for r in brain._q("SELECT DISTINCT ref_id FROM events WHERE ref_type='entry'")}
    drop = []
    for key, rows in groups.items():
        html = [w for _, w, md in rows if not md]
        if not key or not html:
            continue
        drop += [i for i, w, md in rows if md and i not in touched and min(abs((w - h).days) for h in html) <= 3]
    if not dry_run and drop:
        with brain.lock:
            for i in drop:
                brain.db.execute("DELETE FROM tags WHERE entry_id=?", (i,))
                brain.db.execute("DELETE FROM entries WHERE id=?", (i,))
            brain.kv_set("documents_changed", (brain.kv_get("documents_changed") or 0) + 1)
            brain._event("import", data={"kind": "clipping", "removed_twins": len(drop)})
            brain.db.commit()
    return len(drop)


def import_pages(brain: Brain, folder: Path, tags: list[str] | None = None, dry_run: bool = False,
                 markdown: bool = False, skip: list[str] | None = None, refresh: bool = False) -> dict:
    """skip: folder names to leave out (say, a folder of work files). refresh: read again the pages
    already brought in, and put the new copy in place of the old (same entry, so links still hold)."""
    files = [p for p in pages(Path(folder), markdown) if not set(skip or ()) & set(p.relative_to(folder).parts[:-1])]
    added, skipped, failed, seen, refreshed = [], 0, [], set(), 0
    known = {r["path"]: r["key"] for r in brain._q(
        "SELECT json_extract(meta,'$.path') path, json_extract(meta,'$.import_key') key FROM entries "
        "WHERE json_extract(meta,'$.path') IS NOT NULL")} if refresh else {}
    same = {_same(json.loads(r["meta"] or "{}").get("title", ""), r["created_at"][:10]) for r in brain._q(
        "SELECT meta, created_at FROM entries WHERE kind = 'clipping' OR source = 'evernote'")}
    for path in files:
        try:
            pg = read_markdown_clip(path) if path.suffix.lower() == ".md" else read_page(path)
            if len(pg["body"]) < (5 if pg.get("own") else 300):
                raise ValueError("hardly any text in it")
            url = re.sub(r"[?#].*$", "", pg["url"]).rstrip("/")
            key = f"clip:{url}" if url else f"clip:{path.resolve()}"
            twin = _same(pg["title"], pg["saved"].date().isoformat())  # the same article saved twice (HTML and markdown)
            old_key = known.get(str(path.resolve()))
            if old_key:
                key = old_key  # keep the entry it already is
            elif key in seen or _twin(same, pg["title"], pg["saved"]):
                skipped += 1
                continue
            seen.add(key)
            same.add(twin)
            saved, published = pg["saved"], pg["published"]
            when = saved if not published or saved >= published else published  # the day you saved it, if it can be
            when = when if (when.hour or when.minute) else when.replace(hour=9)
            meta = {k: v for k, v in {"publication": pg["publication"], "author": pg["author"], "url": pg["url"],
                                      "published": published.date().isoformat() if published else None,
                                      "saved": saved.date().isoformat(), "path": str(path.resolve())}.items() if v}
            if dry_run:
                added.append({"title": pg["title"], "when": when.date().isoformat(), **meta, "chars": len(pg["body"])})
                continue
            own = pg.get("own")
            if old_key:
                refreshed += brain.refresh_document(pg["title"], pg["body"], when, key=key, meta=meta)
                continue
            eid = brain.import_document(pg["title"], pg["body"], when, key=key, kind="note" if own else "clipping",
                                        source=pg.get("source") or ("evernote" if path.suffix.lower() == ".md" else "clippings"),
                                        tags=[*([] if own else ["clipping"]), *(tags or [])], meta=meta)
            if eid is None:
                skipped += 1
            else:
                added.append({"title": pg["title"], "when": when.date().isoformat(), **meta})
        except Exception as e:  # one bad page shouldn't stop the rest
            failed.append(f"{path.name}: {e}")
    if not dry_run:
        with brain.lock:
            brain._event("import", data={"folder": str(folder), "kind": "clipping", "added": len(added),
                                         "skipped": skipped, "failed": len(failed)})
            brain.db.commit()
    return {"files": len(files), "added": added, "skipped": skipped, "failed": failed, "refreshed": refreshed}
