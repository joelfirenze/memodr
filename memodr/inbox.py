"""The Inbox folder and the first-run welcome: how someone new gets their things in without a terminal.

The Inbox is a plain folder, library/inbox/ next to the brain's data folder. Drop files in it (from Finder,
Explorer, anywhere) and Today offers to bring them in:

  .md .markdown .txt   your writing; a markdown file's front matter (title, date, tags) is used if it has one
  .docx .odt .rtf      Word, OpenDocument and TextEdit files, dated by when they were written if they say so
  .html .htm           saved web pages
  .doc                 old Word files, on a Mac
  .pdf                 on a Mac with nothing extra; elsewhere when poppler's pdftotext is installed.
                       The PDF opens from Memodr afterwards

Each file comes in once, as an article on its own date (front matter, else the file's modified time), and
stays where it is: the Inbox is never emptied behind your back.
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import readers
from .importer import _when, read_markdown
from .reports import pdf_ok

TEXT = {".md", ".markdown", ".txt"}


def folder(brain) -> Path:
    return Path(brain.path).resolve().parent.parent / "library" / "inbox"


def ensure(brain) -> Path:
    """On start: make sure the Inbox folder exists, and decide once whether this brain gets the welcome."""
    f = folder(brain)
    f.mkdir(parents=True, exist_ok=True)
    first_run(brain)
    return f


def _pdf_ok() -> bool:
    return pdf_ok()


def readable(p: Path, pdf: bool) -> bool:
    suffix = p.suffix.lower()
    return suffix in TEXT or suffix in readers.READABLE or (pdf and suffix == ".pdf")


def skipped(brain) -> list[str]:
    """Files and folders (by their name at the top of the Inbox) that you've told Memodr to leave alone."""
    return brain.kv_get("inbox_skip") or []


def _files(brain, include_skipped: bool = False) -> list[Path]:
    f = folder(brain)
    if not f.is_dir():
        return []
    skip = set() if include_skipped else set(skipped(brain))
    out = []
    for p in f.rglob("*"):
        parts = p.relative_to(f).parts
        if p.is_file() and not any(part.startswith(".") for part in parts) and parts[0] not in skip:
            out.append(p)
    return sorted(out)


def _key(brain, p: Path) -> str:
    return "inbox:" + p.relative_to(folder(brain)).as_posix()


def _brought_in(brain) -> set[str]:
    return {r[0] for r in brain.db.execute(
        "SELECT json_extract(meta,'$.import_key') FROM entries WHERE json_extract(meta,'$.import_key') LIKE 'inbox:%'")}


def summary(brain) -> dict:
    """For Today: what's waiting in the Inbox."""
    done = _brought_in(brain)
    pdf = _pdf_ok()
    new = [p for p in _files(brain) if _key(brain, p) not in done]
    ready = [p for p in new if readable(p, pdf)]
    other = [p for p in new if p not in ready]
    return {"folder": str(folder(brain)), "waiting": len(ready), "names": [p.name for p in ready[:5]],
            "cannot": [p.name for p in other[:5]], "cannot_n": len(other), "pdf_ok": pdf,
            "groups": (g := _groups(brain, ready + other)), "skipped": skipped(brain),
            "one_folder": len(g) == 1 and (folder(brain) / g[0]).is_dir()}


def _groups(brain, files: list[Path]) -> list[str]:
    """The names at the top of the Inbox that these files sit under: a folder, or the file itself."""
    f = folder(brain)
    return sorted({p.relative_to(f).parts[0] for p in files})


def skip(brain) -> dict:
    """Leave everything waiting in the Inbox alone: each folder (or loose file) it sits in is skipped, from now on.
    Nothing is moved or deleted; unskip brings it back."""
    done = _brought_in(brain)
    names = _groups(brain, [p for p in _files(brain) if _key(brain, p) not in done])
    with brain.lock:
        brain.kv_set("inbox_skip", sorted(set(skipped(brain)) | set(names)))
        brain.db.commit()
    said = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return {"skipped": names, "inbox": summary(brain),
            "message": f"Skipped {said}. It stays in the folder; Memodr won't offer it again." if names else "Nothing to skip."}


def unskip(brain, names: list[str] | None = None) -> dict:
    """Offer skipped things again: these names, or everything skipped."""
    with brain.lock:
        left = [n for n in skipped(brain) if names is not None and n not in names]
        brain.kv_set("inbox_skip", left)
        brain.db.commit()
    return {"inbox": summary(brain), "message": "Back in the Inbox."}


def _read(p: Path) -> tuple[str, str, datetime, dict]:
    suffix = p.suffix.lower()
    if suffix in (".md", ".markdown"):
        meta, body = read_markdown(p)
        title = str(meta.pop("title", "") or p.stem)
        return title, body, _when(meta, p), {k: v for k, v in meta.items() if k in ("url", "author", "publication", "tags")}
    when = datetime.fromtimestamp(p.stat().st_mtime)
    if suffix == ".txt":
        body = p.read_text(encoding="utf-8", errors="replace").strip()
        first, _, rest = body.partition("\n")
        if 0 < len(first.strip()) <= 120 and rest.strip():
            return first.strip(), rest.strip(), when, {}
        return p.stem.replace("_", " ").replace("-", " "), body, when, {}
    if suffix in readers.READABLE:
        body, title, written = readers.read(p)
        if not title:
            first, _, rest = body.partition("\n")
            first = first.lstrip("# ").strip()
            title = first if 0 < len(first) <= 120 and rest.strip() else p.stem.replace("_", " ").replace("-", " ")
            body = rest.strip() if title == first else body
        return title, body, written or when, {}
    from .reports import clean_pages, pdf_pages
    pages = pdf_pages(p)
    return p.stem.replace("_", " ").replace("-", " "), clean_pages(pages), when, {"pages": len(pages)}


BATCH = 50  # files per press: a huge folder comes in a bit at a time, never all at once by accident


def bring_in(brain, limit: int = BATCH) -> dict:
    """Bring new, readable files from the Inbox into Memodr, up to `limit` at a time. Safe to run again:
    files already in are skipped."""
    done = _brought_in(brain)
    pdf = _pdf_ok()
    added, failed = [], []
    for p in _files(brain):
        key, suffix = _key(brain, p), p.suffix.lower()
        if key in done or not readable(p, pdf):
            continue
        if len(added) + len(failed) >= limit:
            break
        try:
            title, body, when, meta = _read(p)
            tags = meta.pop("tags", None) or []
            tags = tags if isinstance(tags, list) else [t.strip() for t in str(tags).split(",") if t.strip()]
            if suffix == ".pdf":
                meta["url"] = "/library/inbox/" + p.relative_to(folder(brain)).as_posix()
            if not body.strip():
                raise ValueError("no text in it")
            eid = brain.import_document(title, body, when, key=key, kind="article", source="inbox",
                                        tags=["inbox", *tags], meta=meta)
            if eid:
                added.append({"id": eid, "title": title, "date": when.date().isoformat()})
        except Exception as e:  # one unreadable file shouldn't stop the rest
            failed.append({"file": p.name, "why": str(e)[:120]})
    if added:  # search and connections notice the new entries by themselves
        with brain.lock:
            brain._event("inbox", None, None, {"added": len(added), "failed": len(failed)})
            brain.db.commit()
    n, left = len(added), summary(brain)
    msg = (f"Brought in {n} file{'s' if n != 1 else ''}. Each is on its own date in Past." if n
           else "Nothing new to bring in.") + (f" {len(failed)} couldn't be read." if failed else "") + (
           f" {left['waiting']} more waiting: press Bring them in again." if n and left["waiting"] else "")
    return {"added": added, "failed": failed, "message": msg, "inbox": left}


def reveal(brain) -> dict:
    """Open the Inbox folder in Finder / Explorer / the file manager, on the computer running Memodr."""
    f = ensure(brain)
    cmd = ["open", str(f)] if sys.platform == "darwin" else ["explorer", str(f)] if os.name == "nt" else ["xdg-open", str(f)]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return {"message": f"Your Inbox folder is {f}"}
    return {"message": "Opened your Inbox folder."}


# ── first run ────────────────────────────────────────────────────────────────
def first_run(brain) -> None:
    """A brain that starts out empty gets the welcome card; one that already has things in it never does."""
    with brain.lock:
        if brain.kv_get("welcome") is None:
            empty = brain.db.execute("SELECT count(*) FROM entries").fetchone()[0] == 0
            brain.kv_set("welcome", "show" if empty else "skip")
            brain.db.commit()


def welcome(brain) -> dict | None:
    """The getting-started card on Today, until it's put away."""
    if brain.kv_get("welcome") != "show" or brain.kv_get("welcome_done"):
        return None
    return {"brain_file": str(Path(brain.path).resolve()), "inbox": str(folder(brain)), "pdf_ok": _pdf_ok()}


def welcome_again(brain) -> dict:
    """Bring the getting-started card back, for anyone who put it away too soon."""
    with brain.lock:
        brain.kv_set("welcome", "show")
        brain.db.execute("DELETE FROM kv WHERE key='welcome_done'")
        brain.db.commit()
    return {"welcome": welcome(brain), "message": "The welcome is back on Today."}


def welcome_done(brain) -> dict:
    with brain.lock:
        brain.kv_set("welcome_done", datetime.now().isoformat(timespec="seconds"))
        brain.db.commit()
    return {"message": "Put away."}
