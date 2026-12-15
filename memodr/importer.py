"""Bring finished writing into the brain: a folder of markdown files with front matter.

Each file becomes one entry at its original date, so it can come back as an echo,
a forgotten gem or a connection to what you write now. Front matter keys used:
title, published (or date), url, tags, author, source, import_key; the rest of KEEP goes into meta.
Files without front matter still import: the first '# ' heading is the title and
the file's modified time is the date.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .brain import Brain


# front matter worth keeping on the entry (articles, then books)
KEEP = ("url", "author", "publication", "words",
        "store", "ownership", "publisher", "year", "pages", "acquired", "reached", "share_read", "depth",
        "categories", "series", "horizon", "precision",
        "asin", "reading_minutes", "reading_days", "first_read", "finished", "stars", "highlights")


def read_markdown(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    meta: dict = {}
    if text.startswith("---\n"):
        head, sep, rest = text[4:].partition("\n---\n")
        if sep:
            text = rest
            for line in head.splitlines():
                key, colon, value = line.partition(":")
                if not colon or not key.strip():
                    continue
                value = value.strip()
                try:
                    meta[key.strip()] = json.loads(value)
                except ValueError:
                    meta[key.strip()] = value
    body = text.strip()
    if body.startswith("# "):
        first, _, rest = body.partition("\n")
        meta.setdefault("title", first[2:].strip())
        body = rest.strip()
    return meta, body


def _when(meta: dict, path: Path) -> datetime:
    for key in ("published", "date", "created"):
        v = meta.get(key)
        if v:
            dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
            if dt.tzinfo:  # store local wall-clock time, like every other entry
                dt = dt.astimezone().replace(tzinfo=None)
            return dt if (dt.hour or dt.minute) else dt.replace(hour=9)
    return datetime.fromtimestamp(path.stat().st_mtime)


def import_folder(brain: Brain, folder: Path, kind: str = "article", source: str = "import",
                  extra_tags: list[str] | None = None, root: Path | None = None, dry_run: bool = False,
                  refresh: bool = False) -> dict:
    """refresh: a file whose entry is already in Memodr replaces that entry's text, date and details."""
    files = sorted(p for p in Path(folder).rglob("*.md") if p.name.lower() != "readme.md")
    added, skipped, updated, failed = [], 0, 0, []
    for path in files:
        try:
            meta, body = read_markdown(path)
            title = str(meta.pop("title", "") or path.stem)
            when = _when(meta, path)
            tags = meta.pop("tags", []) or []
            tags = tags if isinstance(tags, list) else [t for t in str(tags).split(",") if t.strip()]
            try:
                rel = str(path.resolve().relative_to((root or Path.cwd()).resolve()))
            except ValueError:
                rel = str(path.resolve())
            key = str(meta.get("import_key") or meta.get("medium_id") or meta.get("url") or rel)
            info = {k: v for k, v in meta.items() if k in KEEP}
            info["path"] = rel
            if dry_run:
                added.append(title)
                continue
            eid = brain.import_document(title, body, when, key=key, kind=kind, source=str(meta.get("source") or source),
                                        tags=[*tags, *(extra_tags or [])], meta=info)
            if eid is None and refresh and brain.refresh_document(title, body, when, key=key,
                                                                  tags=[*tags, *(extra_tags or [])], meta=info):
                updated += 1
            elif eid is None:
                skipped += 1
            else:
                added.append(title)
        except Exception as e:  # one bad file shouldn't stop the rest
            failed.append(f"{path.name}: {e}")
    if not dry_run:
        with brain.lock:
            brain._event("import", data={"folder": str(folder), "added": len(added), "skipped": skipped,
                                         "updated": updated, "failed": len(failed)})
            brain.db.commit()
    return {"files": len(files), "added": len(added), "skipped": skipped, "updated": updated, "failed": failed}
