"""Long-range foresight reports (NIC Global Trends, ESPAS, the Commission's Strategic Foresight Reports, ...)
as notes in the library and entries in Memodr, each on the day it was published.

A catalogue (JSON) lists the reports: where the saved copy is, who published it, when, and which year it
looks ahead to. Text comes out of PDFs with poppler's `pdftotext` (brew install poppler) and out of web
pages with the standard library. The text is kept whole, so search can find a phrase anywhere in a report.

  memodr reports library/foresight-reports/catalogue.json
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
_LIGATURES = str.maketrans({"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl", "­": "", " ": " ",
                            " ": " ", " ": " ", "​": "", "﻿": ""})
_BULLET = re.compile(r"^[•▪▫◦●○■□►▶➢✓-]\s*")
_PAGE_NO = re.compile(r"^(?i:page\s*)?(\d{1,4}|[ivxlc]{1,6})$")  # "12", "iv"; a lone "D" is a drop cap, below
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_SPACED = re.compile(r"\b(?:[A-Za-z] ){2,}[A-Za-z]\b")  # "C O N T E S T E D"
_TOC = re.compile(r"\.{6,}|…{3,}|(\d+ \| [^|]+){2,}")  # dot leaders, "1 | KEY THEMES 6 | EXECUTIVE SUMMARY"
_CREDIT = re.compile(r"(/|©|\b(photo|image|cover|credits?)\b:?)\s*(\w[\w .-]*\s)?(unsplash|bigstock|shutterstock|getty|istock"
                     r"|adobe ?stock|alamy|reuters|afp|wikimedia|flickr|pexels|depositphotos|dreamstime)\b", re.I)


# ── text out of PDFs ──────────────────────────────────────────────────────
# On a Mac, PDFKit (built in) reads PDFs when poppler isn't installed, so PDFs need nothing extra there.
_PDFKIT = """ObjC.import("Quartz");
function run(argv) {
  const d = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
  if (!d || d.isNil()) throw new Error("not a PDF");
  const out = [];
  for (let i = 0; i < d.pageCount; i++) { const s = d.pageAtIndex(i).string; out.push(s && !s.isNil() ? s.js : ""); }
  return out.join("\\f") + "\\f";
}"""


def pdf_ok() -> bool:
    """Can this computer read the text out of a PDF?"""
    return bool(shutil.which("pdftotext") or (sys.platform == "darwin" and shutil.which("osascript")))


def pdf_pages(path: Path) -> list[str]:
    exe = shutil.which("pdftotext")
    if exe:
        out = subprocess.run([exe, "-enc", "UTF-8", "-eol", "unix", str(path), "-"], capture_output=True,
                             check=True, timeout=600).stdout.decode("utf-8", "replace")
    elif sys.platform == "darwin" and shutil.which("osascript"):
        out = subprocess.run(["osascript", "-l", "JavaScript", "-e", _PDFKIT, str(path)], capture_output=True,
                             check=True, timeout=600).stdout.decode("utf-8", "replace")
    else:
        raise RuntimeError("reading PDFs on this computer needs poppler's pdftotext (free; see the README)")
    pages = out.split("\f")
    pages = pages[:-1] if pages and not pages[-1].strip() else pages
    if sum(len(p.strip()) for p in pages) < 80 * max(len(pages), 1):  # pictures of text, like a deck of cards
        return ocr_pages(path, len(pages)) or pages
    return pages


def ocr_pages(path: Path, n: int) -> list[str]:
    """Read pages that are images with tesseract (brew install tesseract), one page at a time."""
    ppm, tess = shutil.which("pdftoppm"), shutil.which("tesseract")
    if not (ppm and tess):
        return []
    pages = []
    with tempfile.TemporaryDirectory() as d:
        for i in range(1, n + 1):
            subprocess.run([ppm, "-r", "200", "-f", str(i), "-l", str(i), "-png", "-singlefile", str(path), f"{d}/p"],
                           check=True, timeout=120, capture_output=True)
            pages.append(subprocess.run([tess, f"{d}/p.png", "-"], capture_output=True, timeout=300)
                         .stdout.decode("utf-8", "replace"))
    return pages


def _key(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.lower().split()))


def _join(lines: list[str]) -> str:
    out = ""
    for line in lines:
        if out.endswith("-") and line[:1].islower() and not out.endswith(" -"):
            out = out[:-1] + line  # a word split across lines
        else:
            out = f"{out} {line}" if out else line
    return " ".join(out.split())


def clean_pages(pages: list[str]) -> str:
    """Page texts → paragraphs: running heads and page numbers dropped, lines and hyphenated words rejoined,
    paragraphs split by a page or column break put back together, bullets kept as list items."""
    split = [[l.strip() for l in _CONTROL.sub("", p.translate(_LIGATURES)).split("\n")] for p in pages]
    edges: Counter = Counter()
    for lines in split:
        ne = [l for l in lines if l]
        edges.update({_key(l) for l in ne[:3] + ne[-3:]})
    running = {k for k, c in edges.items() if c >= max(4, len(split) // 4) and len(k) < 140}

    blocks: list[list[str]] = []
    for lines in split:
        cur: list[str] = []
        for line in lines + [""]:
            if line and (_key(line) in running or _PAGE_NO.match(line)):
                continue
            if not line or _BULLET.match(line):
                if cur:
                    blocks.append(cur)
                cur = [line] if line else []
                continue
            cur.append(line)
    # first pass: p (paragraph), li (list item), h (heading), s (short and in capitals: a heading or a chart label),
    # x (short: a chart label); paragraphs split by a page or column break are put back together
    items: list[list[str]] = []
    drop_cap = ""
    for b in blocks:
        if len(b) == 1 and re.fullmatch(r"[A-Z]", b[0]):  # a big first letter, set apart: "W" + "elcome to ..."
            drop_cap = b[0]
            continue
        bullet = bool(_BULLET.match(b[0]))
        text = _SPACED.sub(lambda m: m.group().replace(" ", ""), _join([_BULLET.sub("", b[0]), *b[1:]] if bullet else b))
        if drop_cap and text[:1].isalpha() and (text[:1].islower() or len(text.split()) >= 8):
            text = drop_cap + text
        drop_cap = ""
        letters, words = sum(c.isalpha() for c in text), len(text.split())
        if letters < 3 or letters < 0.45 * len(text) or _TOC.search(text):  # tables of figures, contents pages
            continue
        if words <= 10 and _CREDIT.search(text):  # "Bastien Herve / Unsplash"
            continue
        caps = sum(c.isupper() for c in text) >= 0.8 * letters
        last = next((i for i in range(len(items) - 1, -1, -1) if items[i][0] not in "sx"), None)
        if (last is not None and items[last][0] in ("p", "li") and text[:1].islower()
                and not items[last][1].endswith((".", "!", "?", ":", "”", '"'))):
            items[last][1] += f" {text}"
        elif bullet:
            items.append(["li", text])
        elif words <= 3 and not text.endswith((".", "!", "?", ":")):
            items.append(["s" if caps else "x", text])
        else:
            items.append(["h" if caps and words <= 16 else "p", text])

    # second pass: a short line in capitals is a heading when prose follows it; repeats go, and so do headings
    # printed three times or more (running heads on some pages only) or run together from wide letter-spacing
    def squash(t: str) -> str:
        return re.sub(r"^\d+|\d+$", "", re.sub(r"[^A-Z0-9]", "", t.upper()))  # "12 GLOBAL TRENDS" = "GLOBAL TRENDS 14"
    heads = Counter(squash(t) for k, t in items if k in ("h", "s"))
    out: list[str] = []
    seen: set[str] = set()
    for i, (kind, text) in enumerate(items):
        if kind == "x":
            continue
        if kind == "s":
            nxt = next((it for it in items[i + 1:] if it[0] != "x"), None)
            if not nxt or nxt[0] != "p" or len(nxt[1].split()) < 25:
                continue
            kind = "h"
        if kind == "h":
            if (squash(text) in ("CONTENTS", "TABLEOFCONTENTS") or heads[squash(text)] >= 3
                    or max(len(w) for w in text.split()) >= 22 or f"### {text}" in out[-6:]
                    or (len(text.split()) > 1 and len(squash(text)) < 3 * len(text.split()))):  # "O N AL I N", "PT BG HU"
                continue
            out.append(f"### {text}")
        elif kind == "li":
            out.append(f"- {text}")
        else:
            key = " ".join(text.lower().split())
            if len(key.split()) >= 4 and key in seen:  # a cover or a box printed twice
                continue
            seen.add(key)
            out.append(text)
    return "".join((("\n" if j and o.startswith("- ") and out[j - 1].startswith("- ") else "\n\n") if j else "") + o
                   for j, o in enumerate(out)).strip()


# ── text out of web pages ─────────────────────────────────────────────────
class _Markdown(HTMLParser):
    BLOCKS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr", "blockquote", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.buf, self.prefix, self.skip = [], [], "", 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "header", "footer"):
            self.skip += 1
        if tag in self.BLOCKS:
            self.flush()
        if tag in ("h1", "h2", "h3", "h4"):
            self.prefix = "#" * max(2, int(tag[1])) + " "
        elif tag == "li":
            self.prefix = "- "

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "header", "footer"):
            self.skip = max(0, self.skip - 1)
        if tag in self.BLOCKS:
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)

    def flush(self):
        text = " ".join("".join(self.buf).translate(_LIGATURES).split())
        if text:
            self.out.append(self.prefix + text)
        self.buf, self.prefix = [], ""


def html_text(path: Path) -> str:
    p = _Markdown()
    p.feed(Path(path).read_text(encoding="utf-8", errors="replace"))
    p.flush()
    return "\n\n".join(p.out)


# ── catalogue → notes ─────────────────────────────────────────────────────
def load_catalogue(path: Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    base = Path(path).parent
    for r in data["reports"]:
        r["path"] = base / r["file"]
        y, *md = (int(x) for x in str(r["published"]).split("-"))
        m, d = (md + [None, None])[:2]
        r["when"] = datetime(y, m or 7, d or 1, 9, 0)  # a year alone sits mid-year
        r["precision"] = "day" if d else "month" if m else "year"
        r["label"] = f"{d} {MONTHS[m - 1]} {y}" if d else f"{MONTHS[m - 1]} {y}" if m else str(y)
    return data["reports"]


def extract(report: dict) -> tuple[str, int | None]:
    path = report["path"]
    if path.suffix.lower() == ".pdf":
        pages = pdf_pages(path)
        return clean_pages(pages), len(pages)
    text = html_text(path)
    head, sep, rest = text.partition("\n\n## ")  # a web page: start at its first heading, not the site's menu
    text = f"## {rest}" if sep and head.count("\n\n") < 12 else text
    return text.removesuffix("Back to top").strip(), None


def _slug(s: str, n: int = 70) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:n].rstrip("-")


def note(report: dict, text: str, pages: int | None) -> tuple[str, str]:
    who = ", ".join(report.get("authors") or [])
    line = [f"{report['publisher']}, {report['label']}."]
    if report.get("horizon"):
        line.append(f"Looks ahead to {report['horizon']}.")
    if pages:
        line.append(f"{pages} pages.")
    if who:
        line.append(f"By {who}.")
    if report.get("context"):
        line.append(report["context"])
    front = {"title": report["title"], "author": who or None, "publication": report["publisher"],
             "date": report["when"].isoformat(), "precision": report["precision"], "url": report["url"],
             "series": report["series"], "horizon": report.get("horizon"), "pages": pages,
             "import_key": f"report:{report['key']}", "source": "foresight-reports",
             "tags": ["foresight", *report.get("tags", [])]}
    head = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in front.items() if v not in (None, "", []))
    body = f"# {report['title']}\n\n{' '.join(line)}\n\n{text}\n"
    return f"{report['when']:%Y-%m}-{_slug(report['key'])}.md", f"---\n{head}\n---\n\n{body}"


def index(reports: list[dict], notes: dict[str, str], notes_dir: str = "reports") -> str:
    out = ["# Foresight reports", "",
           "Long-range foresight from governments and the people who wrote it, each saved as published "
           "(in `source/`) and as text (in `reports/`), and in Memodr on the day it came out.", ""]
    for series in dict.fromkeys(r["series"] for r in reports):
        group = sorted((r for r in reports if r["series"] == series), key=lambda r: r["when"])
        out += [f"## {series} ({len(group)})", "", "| Published | Report | Looks ahead to |", "|---|---|---|"]
        for r in group:
            out.append(f"| {r['label']} | [{r['title']}]({notes_dir}/{notes[r['key']]}) · [original]({r['url']}) "
                       f"| {r.get('horizon') or ''} |")
        out.append("")
    return "\n".join(out)
