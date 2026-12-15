"""Reading the files people actually have: Word, OpenDocument, RTF (TextEdit's default), web pages, and on a Mac
old .doc files. Standard library only, so nothing extra to install.

Each reader returns (text, title or None, written-on datetime or None). The text keeps paragraphs apart with a
blank line; Word and OpenDocument headings become markdown headings.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

READABLE = {".docx", ".odt", ".rtf", ".html", ".htm"} | ({".doc"} if sys.platform == "darwin" else set())


def read(p: Path) -> tuple[str, str | None, datetime | None]:
    suffix = p.suffix.lower()
    if suffix == ".docx":
        return _docx(p)
    if suffix == ".odt":
        return _odt(p)
    if suffix == ".rtf":
        return rtf_text(p.read_bytes().decode("latin-1")).strip(), None, None
    if suffix in (".html", ".htm"):
        return _html(p.read_text(encoding="utf-8", errors="replace"))
    if suffix == ".doc":
        return _textutil(p), None, None
    raise ValueError(f"can't read {p.name}")


def _when(s: str | None) -> datetime | None:
    """A written-on date from a document's own properties, if it's a believable one."""
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.strip().replace("Z", "")[:19])
    except ValueError:
        return None
    return d if 1985 <= d.year and d <= datetime.now() else None


def _join(paras: list[str]) -> str:
    return "\n\n".join(t for t in (p.strip() for p in paras) if t)


# ── Word (.docx) ────────────────────────────────────────────────────────────
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DC = "{http://purl.org/dc/elements/1.1/}"
DCTERMS = "{http://purl.org/dc/terms/}"


def _docx(p: Path):
    with zipfile.ZipFile(p) as z:
        doc = ET.fromstring(z.read("word/document.xml"))
        core = ET.fromstring(z.read("docProps/core.xml")) if "docProps/core.xml" in z.namelist() else None
    paras = []
    for para in doc.iter(W + "p"):
        bits = []
        for el in para.iter():
            if el.tag == W + "t":
                bits.append(el.text or "")
            elif el.tag == W + "tab":
                bits.append("\t")
            elif el.tag in (W + "br", W + "cr"):
                bits.append("\n")
        text = "".join(bits)
        style = para.find(f"{W}pPr/{W}pStyle")
        level = re.match(r"heading\s*(\d)", (style.get(W + "val") or "") if style is not None else "", re.I)
        if level and text.strip():
            text = "#" * min(int(level.group(1)), 6) + " " + text.strip()
        paras.append(text)
    title = when = None
    if core is not None:
        t = core.find(DC + "title")
        title = (t.text or "").strip() or None if t is not None else None
        c = core.find(DCTERMS + "created")
        when = _when(c.text if c is not None else None)
    return _join(paras), title, when


# ── OpenDocument (.odt) ─────────────────────────────────────────────────────
TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
META = "{urn:oasis:names:tc:opendocument:xmlns:meta:1.0}"


def _odt_text(el) -> str:
    out = [el.text or ""]
    for child in el:
        if child.tag == TEXT + "s":
            out.append(" " * int(child.get(TEXT + "c", "1")))
        elif child.tag == TEXT + "tab":
            out.append("\t")
        elif child.tag == TEXT + "line-break":
            out.append("\n")
        else:
            out.append(_odt_text(child))
        out.append(child.tail or "")
    return "".join(out)


def _odt(p: Path):
    with zipfile.ZipFile(p) as z:
        doc = ET.fromstring(z.read("content.xml"))
        meta = ET.fromstring(z.read("meta.xml")) if "meta.xml" in z.namelist() else None
    paras = []
    for el in doc.iter():
        if el.tag == TEXT + "p":
            paras.append(_odt_text(el))
        elif el.tag == TEXT + "h":
            level = int(el.get(TEXT + "outline-level", "1"))
            paras.append("#" * min(level, 6) + " " + _odt_text(el).strip())
    title = when = None
    if meta is not None:
        t = meta.find(f".//{DC}title")
        title = (t.text or "").strip() or None if t is not None else None
        c = meta.find(f".//{META}creation-date")
        when = _when(c.text if c is not None else None)
    return _join(paras), title, when


# ── RTF (TextEdit's default) ────────────────────────────────────────────────
_RTF = re.compile(r"\\([a-z]{1,32})(-?\d{1,10})?[ ]?|\\'([0-9a-f]{2})|\\([^a-z])|([{}])|[\r\n]+|(.)", re.I | re.S)
_SKIP = {  # groups that hold settings, not words
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "header", "headerl", "headerr", "headerf", "footer",
    "footerl", "footerr", "footerf", "listtable", "listoverridetable", "rsidtbl", "generator", "themedata",
    "colorschememapping", "latentstyles", "datastore", "xmlnstbl", "mmathPr", "expandedcolortbl", "filetbl",
    "revtbl", "object", "fldinst", "nonshppict", "bkmkstart", "bkmkend", "pgdsctbl",
}
_SAY = {"par": "\n", "sect": "\n\n", "page": "\n\n", "line": "\n", "tab": "\t", "emdash": "—", "endash": "–",
        "emspace": " ", "enspace": " ", "qmspace": " ", "bullet": "•", "lquote": "‘", "rquote": "’",
        "ldblquote": "“", "rdblquote": "”"}


def rtf_text(raw: str) -> str:
    stack, skip, uc, pending, out = [], False, 1, 0, []
    for m in _RTF.finditer(raw):
        word, arg, hexc, sym, brace, ch = m.groups()
        if brace:
            pending = 0
            if brace == "{":
                stack.append((uc, skip))
            elif stack:
                uc, skip = stack.pop()
        elif sym is not None:
            pending = 0
            if sym == "*":
                skip = True
            elif skip:
                continue
            elif sym in "\r\n":  # TextEdit ends lines with a backslash
                out.append("\n")
            elif sym == "~":
                out.append("\u00a0")
            elif sym in "{}\\":
                out.append(sym)
        elif word:
            pending = 0
            if word in _SKIP:
                skip = True
            elif skip:
                continue
            elif word in _SAY:
                out.append(_SAY[word])
            elif word == "uc":
                uc = int(arg or 1)
            elif word == "u":
                n = int(arg or 0)
                out.append(chr(n + 65536 if n < 0 else n))
                pending = uc
        elif hexc:
            if pending:
                pending -= 1
            elif not skip:
                out.append(bytes([int(hexc, 16)]).decode("cp1252", "replace"))
        elif ch is not None:
            if pending:
                pending -= 1
            elif not skip:
                out.append(ch)
    text = "".join(out).encode("utf-16", "surrogatepass").decode("utf-16", "replace")  # emoji come as pairs
    return re.sub(r"\n{3,}", "\n\n", text)


# ── Web pages (.html) ───────────────────────────────────────────────────────
class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "section",
             "article", "header", "footer", "ul", "ol", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.title, self._skip, self._in_title = [], [], 0, False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg", "nav"):
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCK:
            self.out.append("\n\n" if tag != "br" else "\n")
            if tag in ("h1", "h2", "h3") and not self._skip:
                self.out.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg", "nav") and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self.BLOCK:
            self.out.append("\n\n")

    def handle_data(self, data):
        if self._in_title:
            self.title.append(data)
        elif not self._skip:
            self.out.append(re.sub(r"\s+", " ", data))


def _html(raw: str):
    p = _Text()
    p.feed(raw)
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", "".join(p.out))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return re.sub(r"^#+ *$", "", text, flags=re.M).strip(), " ".join("".join(p.title).split()) or None, None


# ── old Word (.doc), on a Mac ───────────────────────────────────────────────
def _textutil(p: Path) -> str:
    exe = shutil.which("textutil")
    if not exe:
        raise ValueError(f"can't read {p.name}")
    return subprocess.run([exe, "-convert", "txt", "-stdout", str(p)], capture_output=True, check=True,
                          timeout=120).stdout.decode("utf-8", "replace").strip()
