"""The brain: one SQLite file, an append-only log of entries, derived items that
look forward (loops, predictions, capsules), and a time engine that decides what
deserves attention today.

Every surface (web server, CLI, MCP server) goes through this class.
"""
from __future__ import annotations

import json
import random
import re
import sqlite3
import sys
import threading
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from . import cache, topics
from .parse import _add_months, dfmt, parse
from .textsim import Index, tokens

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS entries(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  text TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'note',
  source TEXT NOT NULL DEFAULT 'web',
  ref_id INTEGER,
  meta TEXT NOT NULL DEFAULT '{}',
  resurface_at TEXT,
  resurface_interval INTEGER,
  last_resurfaced TEXT
);
CREATE INDEX IF NOT EXISTS entries_created ON entries(created_at);
CREATE INDEX IF NOT EXISTS entries_import_key ON entries(json_extract(meta,'$.import_key'));
CREATE INDEX IF NOT EXISTS entries_kind ON entries(kind, created_at);
CREATE TABLE IF NOT EXISTS rewritten(seq INTEGER PRIMARY KEY AUTOINCREMENT, entry_id INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS entry_rewritten AFTER UPDATE OF text, kind, meta ON entries
  WHEN OLD.text IS NOT NEW.text OR OLD.kind IS NOT NEW.kind OR OLD.meta IS NOT NEW.meta
  BEGIN INSERT INTO rewritten(entry_id) VALUES(NEW.id); END;
CREATE TRIGGER IF NOT EXISTS entry_deleted AFTER DELETE ON entries
  BEGIN INSERT INTO rewritten(entry_id) VALUES(OLD.id); END;
CREATE TABLE IF NOT EXISTS tags(entry_id INTEGER, tag TEXT, kind TEXT, PRIMARY KEY(entry_id, tag, kind));
CREATE INDEX IF NOT EXISTS tags_tag ON tags(tag);
CREATE TABLE IF NOT EXISTS loops(
  id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id INTEGER, text TEXT NOT NULL, due_at TEXT,
  status TEXT NOT NULL DEFAULT 'open', created_at TEXT, touched_at TEXT, closed_at TEXT,
  snoozed_until TEXT, origin TEXT NOT NULL DEFAULT 'rules');
CREATE TABLE IF NOT EXISTS predictions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id INTEGER, claim TEXT NOT NULL, probability REAL NOT NULL,
  resolve_by TEXT NOT NULL, outcome INTEGER, resolved_at TEXT, created_at TEXT,
  origin TEXT NOT NULL DEFAULT 'rules');
CREATE TABLE IF NOT EXISTS capsules(
  id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id INTEGER, text TEXT NOT NULL, deliver_at TEXT NOT NULL,
  opened_at TEXT, created_at TEXT, is_review INTEGER NOT NULL DEFAULT 0,
  origin TEXT NOT NULL DEFAULT 'rules');
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, type TEXT NOT NULL,
  ref_type TEXT, ref_id INTEGER, data TEXT);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS shows(
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, author TEXT, feed TEXT NOT NULL UNIQUE, link TEXT,
  followed_at TEXT NOT NULL, since TEXT NOT NULL, checked_at TEXT, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS episodes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, show_id INTEGER NOT NULL, guid TEXT NOT NULL, title TEXT NOT NULL,
  published TEXT NOT NULL, url TEXT, audio TEXT, minutes INTEGER, summary TEXT, found_at TEXT,
  status TEXT NOT NULL DEFAULT 'waiting', ask_after TEXT, not_yet INTEGER NOT NULL DEFAULT 0,
  answered_at TEXT, entry_id INTEGER, UNIQUE(show_id, guid));
CREATE TABLE IF NOT EXISTS cards(
  id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE, title TEXT NOT NULL, author TEXT,
  origin TEXT NOT NULL, shelf TEXT, entry_id INTEGER, status TEXT NOT NULL DEFAULT 'waiting',
  read_at TEXT, precision TEXT, line TEXT, ask_after TEXT, asked INTEGER NOT NULL DEFAULT 0,
  answered_at TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pile(
  id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE, entry_id INTEGER, title TEXT NOT NULL,
  author TEXT, url TEXT, kind TEXT, series TEXT, position INTEGER, published TEXT, why TEXT,
  status TEXT NOT NULL DEFAULT 'waiting', added_at TEXT NOT NULL, answered_at TEXT);
"""

PRIVATE_TAGS = {"private", "noresurface"}
DOCUMENT_KINDS = {"article", "book", "episode", "report", "chat", "clipping"}  # writing, reading, listening, talking with Claude, saved pages: stored whole, never parsed for loops/predictions
REPORT_INDEX_CHARS = 40_000  # long reports: search and connections read the opening (summary, first chapters)
WEEKDAY_QUESTIONS = [
    "What would make this week feel like a win?",
    "What's something you've changed your mind about recently?",
    "What are you quietly avoiding?",
    "Who helped you lately, and do they know?",
    "What did you learn this week that you'd want to remember in a year?",
    "What gave you energy this week, and what drained it?",
    "Looking at next week: what's the one thing that matters most?",
]


def iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def to_dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def to_date(s: str) -> date:
    return date.fromisoformat(s[:10])


def fmt_day(d: date) -> str:
    return dfmt(d, "%a %-d %b") + ("" if d.year == date.today().year else d.strftime(" %Y"))


def _short(text: str, n: int = 70) -> str:
    """The opening words of a note, for a one-line mention."""
    line = (text or "").strip().split("\n", 1)[0]
    return line if len(line) <= n else line[:n].rsplit(" ", 1)[0] + "…"


def ago(then: datetime | date, now: datetime) -> str:
    then_d = then.date() if isinstance(then, datetime) else then
    days = (now.date() - then_d).days
    if days <= 0:
        if isinstance(then, datetime):
            mins = int((now - then).total_seconds() // 60)
            if mins < 2:
                return "just now"
            if mins < 60:
                return f"{mins} min ago"
            return f"{mins // 60}h ago"
        return "today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return f"{days} days ago"
    if days < 30:
        w = days // 7
        return f"{w} week{'s' if w > 1 else ''} ago"
    if days < 365:
        m = max(1, round(days / 30.44))
        return f"{m} month{'s' if m > 1 else ''} ago"
    y = days / 365.25
    if y < 1.5:
        return "1 year ago"
    return f"{round(y)} years ago"


def until(d: date, today: date) -> str:
    n = (d - today).days
    if n < -1:
        return f"{-n} days overdue"
    if n == -1:
        return "due yesterday"
    if n == 0:
        return "due today"
    if n == 1:
        return "tomorrow"
    if n < 7:
        return f"in {n} days · {d.strftime('%a')}"
    if n < 60:
        return f"in {round(n / 7)} weeks"
    if n < 365:
        return f"in {round(n / 30.44)} months"
    return f"in {n / 365.25:.1f} years"


_MD_IMG = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MD_MARK = re.compile(r"\*\*|\*|`")
NUM_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
             "eleven", "twelve"]


def excerpt(body: str, n: int = 280) -> str:
    """The opening of a markdown document as plain text: skips headings, images and code."""
    parts, size = [], 0
    for block in (body or "").split("\n\n"):
        b = block.strip()
        if not b or b.startswith(("#", "!", "```", "[Embedded")):
            continue
        b = _MD_MARK.sub("", _MD_LINK.sub(r"\1", _MD_IMG.sub("", b)))
        b = " ".join(line.lstrip("> ").lstrip("- ") for line in b.splitlines()).strip()
        if len(b) < 2:
            continue
        if parts and parts[-1][-1] not in ".!?:;…\"'”’)":
            parts[-1] += "."  # a byline or list item running into the next paragraph
        parts.append(b)
        size += len(b)
        if size >= n:
            break
    t = " ".join(parts)
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…"


def _letters(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def split_document(text: str, title: str) -> str:
    """Documents are stored as 'title\\n\\nbody'; return the body, without a heading that only repeats
    the title (Medium often opens with one, punctuated a little differently)."""
    head, sep, body = text.partition("\n\n")
    if not (sep and head.strip() == title.strip()):
        return text
    first, sep2, rest = body.partition("\n\n")
    if sep2 and first.startswith("#") and _letters(first.lstrip("# ").replace("*", "")) == _letters(title):
        return rest
    return body


def _overlap(a: str, b: str) -> float:
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


class _Rows:
    """A finished SELECT: rows already read, handed out the way a cursor would."""

    def __init__(self, rows: list):
        self._it = iter(rows)

    def __iter__(self):
        return self._it

    def fetchone(self):
        return next(self._it, None)

    def fetchall(self) -> list:
        return list(self._it)


_WRITES = re.compile(r"\s*(?:(?:INSERT|REPLACE)(?:\s+OR\s+\w+)?\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)\s+(\w+)", re.I)
_READS = re.compile(r"\s*(?:SELECT|PRAGMA|EXPLAIN|BEGIN|COMMIT)\b", re.I)


class _Connection(sqlite3.Connection):
    """One connection shared by every request. Python keeps one prepared statement per SQL text, so two
    threads asking the same question at once would trip over each other ("bad parameter or other API
    misuse") or get each other's answers. Each statement runs, and is read to the end, one at a time.
    This gate is only ever held for one statement; Brain.lock is what keeps a whole change together."""

    def __init__(self, *args, **kwargs):
        self._gate = threading.RLock()
        self._writes: Counter = Counter()  # changes made here, by table ("*": could be any)
        super().__init__(*args, **kwargs)

    def _note(self, sql: str) -> None:
        if m := _WRITES.match(sql):
            self._writes[m[1].lower()] += 1
        elif not _READS.match(sql):
            self._writes["*"] += 1

    def version(self, tables) -> tuple:
        """Changes whenever one of these tables might have: by this Memodr, or (any table) by another program,
        such as the command line or an AI assistant using the same brain."""
        with self._gate:
            return (super().execute("PRAGMA data_version").fetchone()[0], self._writes["*"],
                    *(self._writes[t] for t in tables))

    def execute(self, sql, args=()):
        with self._gate:
            self._note(sql)
            cur = super().execute(sql, args)
            return cur if cur.description is None else _Rows(cur.fetchall())

    def executemany(self, sql, rows):
        with self._gate:
            self._note(sql)
            return super().executemany(sql, rows)

    def executescript(self, sql):
        with self._gate:
            self._writes["*"] += 1
            return super().executescript(sql)

    def commit(self):
        with self._gate:
            super().commit()

    def rollback(self):
        with self._gate:
            self._writes["*"] += 1
            super().rollback()

    def close(self):
        with self._gate:  # closing under a statement another thread is running would crash Python itself
            super().close()


class Brain:
    def __init__(self, path: str | Path, llm=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False, timeout=10, factory=_Connection)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        self.llm = llm
        self._memo = cache.Memo()
        self._index: Index | None = None
        self._index_key: tuple | None = None  # (newest entry, newest rewrite) the index has seen
        self._index_lock = threading.RLock()  # never take self.lock while holding this one
        self._topic_df: tuple | None = None  # topics._doc_freq
        self._unsaved = 0  # entries the index has taken in since it was last on disk
        self.serving = False  # set by the server: long work on the index goes in the background
        self._rebuilding = False

    # ── helpers ────────────────────────────────────────────────────────────
    def _q(self, sql: str, args=()) -> list[sqlite3.Row]:
        return self.db.execute(sql, args).fetchall()

    def _one(self, sql: str, args=()):
        return self.db.execute(sql, args).fetchone()

    def _event(self, type_: str, ref_type: str | None = None, ref_id: int | None = None, data=None, at=None):
        self.db.execute("INSERT INTO events(at,type,ref_type,ref_id,data) VALUES(?,?,?,?,?)",
                        (iso(at or datetime.now()), type_, ref_type, ref_id, json.dumps(data) if data else None))

    def kv_get(self, key: str):
        r = self._one("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(r["value"]) if r else None

    def kv_set(self, key: str, value) -> None:
        self.db.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, json.dumps(value)))

    def remember(self, name: str, key, tables: tuple, make):
        """make(), or its last answer if none of these tables has changed since. Give `key` everything else the
        answer depends on (what was asked, the day)."""
        return self._memo.get((name, key), self.db.version(tables), make)

    def per_entry(self, name: str, key, where: str, args: tuple, fn, limit: int | None = None) -> dict:
        """{id: fn(row)} for the entries that match `where` (fn's None: leave it out), the oldest `limit` of them.
        Reading every entry takes seconds in a big brain, so it's done once: after that only entries that are new
        or rewritten are looked at. It goes a stretch at a time, letting other requests in between, so don't
        hold self.lock around it. fn may use nothing but the row."""
        now = self._entries_key()
        kept, found, start = self._memo.peek((name, key)), {}, 0
        redo = self._rewritten_since(kept[0], now) if kept else None
        if redo is not None and len(redo) <= 500 and not (limit and len(kept[1]) >= limit and redo & kept[1].keys()):
            found, start = {i: v for i, v in kept[1].items() if i not in redo}, kept[0][0]
        else:
            redo = set()

        def take(span: str, more: tuple) -> None:
            for r in self._q(f"SELECT * FROM entries WHERE {span} AND kind != 'capsule' AND ({where}) ORDER BY id", (*more, *args)):
                if (v := fn(r)) is not None:
                    found[r["id"]] = v
        if again := [i for i in redo if i <= start]:
            take(f"id IN ({','.join(map(str, again))})", ())
        while start < now[0] and not (limit and len(found) >= limit):
            end = min(start + 250, now[0])
            take("id > ? AND id <= ?", (start, end))
            start = end
        found = dict(sorted(found.items())[:limit])
        self._memo.put((name, key), now, found)
        return found

    def _rewritten_since(self, old: tuple, now: tuple) -> set[int] | None:
        """Entries edited or deleted between two _entries_key()s; None if `old` isn't from this brain's past."""
        if now[1] < old[1]:
            return None
        return {r[0] for r in self._q("SELECT entry_id FROM rewritten WHERE seq > ? AND seq <= ?", (old[1], now[1]))} \
            if now[1] > old[1] else set()

    def index(self, wait: bool = True) -> Index | None:
        """The search index, up to date. New, edited and deleted entries are worked into it; only the first time
        ever (or after most of the brain changed) is it built from scratch. With wait=False: as it stands, or
        None if it's still being built, for when the index is a nice extra."""
        if not wait and self.serving and self._index is None:
            return None
        if not self._index_lock.acquire(blocking=wait):
            return self._index
        try:
            if self._index is None and (saved := cache.load_index(self)):
                self._index, self._index_key, self._topic_df = saved
            key = self._entries_key()
            fits = self._index is not None and self._catch_up(key)
            if not fits and self._index is not None and self.serving and self._index.n >= cache.WORTH_SAVING:
                self._rebuild_soon()
            elif not fits:
                self._index, self._index_key, self._topic_df = Index(lambda: self._index_docs(key[0])), key, None
                self._save_index()
            elif self._index.stale():
                if not self.serving:
                    self._index = None
                    cache.index_path(self).unlink(missing_ok=True)
                    return self.index()
                self._rebuild_soon()
            return self._index
        finally:
            self._index_lock.release()

    def _entries_key(self) -> tuple:
        return (self._one("SELECT max(id) FROM entries")[0] or 0, self._one("SELECT max(seq) FROM rewritten")[0] or 0)

    def _catch_up(self, key: tuple) -> bool:
        """Work what's changed into the index. False if that's so much that building it again is quicker, or if
        this isn't the brain it was made from."""
        old = self._index_key
        if key == old:
            return True
        redo = self._rewritten_since(old, key)
        if redo is None:
            return False
        redo = {i for i in redo if i <= old[0]}  # newer ones are read below anyway
        if len(redo) * 8 > self._index.n:
            return False
        rows = self._q("SELECT id, text, kind, meta FROM entries WHERE id > ? AND id <= ? AND kind != 'capsule'", (old[0], key[0]))
        ids = list(redo)
        for a in range(0, len(ids), 500):
            some = ids[a:a + 500]
            rows += self._q(f"SELECT id, text, kind, meta FROM entries WHERE id IN ({','.join('?' * len(some))}) "
                            "AND kind != 'capsule'", some)
        if redo:
            self._index.remove(redo)
        self._index.add({r["id"]: self._index_text(r) for r in rows})
        self._index_key = (max(old[0], key[0]), key[1])
        self._unsaved += len(redo) + len(rows)
        if self._unsaved >= 200:
            self._save_index()
        return True

    def _save_index(self) -> None:
        self._unsaved = 0
        if self._index.n < cache.WORTH_SAVING:
            return
        try:
            cache.save_index(self, self._index, self._index_key, self._topic_df)
        except OSError as e:  # a full disk shouldn't stop a search
            sys.stderr.write(f"  search index not saved: {e}\n")

    def _index_docs(self, upto: int):
        """(id, what it's about) for every entry, a few hundred at a time: a big brain is never all in memory."""
        last = 0
        while rows := self._q("SELECT id, text, kind, meta FROM entries WHERE id > ? AND id <= ? AND kind != 'capsule' "
                              "ORDER BY id LIMIT 500", (last, upto)):
            for r in rows:
                yield r["id"], self._index_text(r)
            last = rows[-1]["id"]

    def _build_apart(self) -> tuple:
        """A new index and word counts, read over a connection of their own so the app stays quick meanwhile."""
        other = Brain(self.path)
        try:
            key = other._entries_key()
            other._index, other._index_key = Index(lambda: other._index_docs(key[0])), key
            topics._doc_freq(other)
            return other._index, key, other._topic_df
        finally:
            other.db.close()

    def warm(self) -> None:
        """For the server, as it starts: have the index ready, from disk if it's there. Searches wait for it;
        everything else carries on."""
        self.serving = True
        with self._index_lock:
            if self._index is None:
                saved = cache.load_index(self)
                self._index, self._index_key, self._topic_df = saved or self._build_apart()
                if not saved:
                    self._save_index()
            self.index()
            if self._topic_df is None:
                topics._doc_freq(self)
                self._save_index()

    def _rebuild_soon(self) -> None:
        """The index has grown a lot since it was built: weigh its words again in the background, and use it as it
        is until then."""
        if self._rebuilding:
            return
        self._rebuilding = True

        def run():
            try:
                made = self._build_apart()
                with self._index_lock:
                    self._index, self._index_key, self._topic_df = made
                    self._save_index()
            finally:
                self._rebuilding = False
        threading.Thread(target=run, daemon=True).start()

    @staticmethod
    def _index_text(r) -> str:
        """What an entry is about. A book note is mostly the same reading log ("last opened on ...,
        bought on ..."), which would make every book look like every other: index what the book is."""
        if r["kind"] == "report":
            return r["text"][:REPORT_INDEX_CHARS]
        if r["kind"] != "book":
            return r["text"]
        meta = json.loads(r["meta"] or "{}")
        about = r["text"].partition("\n## About the book\n")[2]
        stuck = "" if "## What stuck" in about else r["text"].partition("\n## What stuck\n")[2]
        return "\n".join(filter(None, [meta.get("title"), meta.get("author"), about, stuck]))

    def _sealed_ids(self, today: date) -> set[int]:
        return {r["entry_id"] for r in self._q(
            "SELECT entry_id FROM capsules WHERE opened_at IS NULL AND deliver_at > ? AND is_review = 0 AND origin != 'scheduled'",
            (today.isoformat(),))}

    def _hydrate(self, rows, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now()
        rows = list(rows)
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        marks = ",".join("?" * len(ids))
        tags, loops, preds, caps = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
        for t in self._q(f"SELECT * FROM tags WHERE entry_id IN ({marks})", ids):
            tags[(t["entry_id"], t["kind"])].append(t["tag"])
        for l in self._q(f"SELECT * FROM loops WHERE entry_id IN ({marks})", ids):
            loops[l["entry_id"]].append(self._loop(l, now))
        for p in self._q(f"SELECT * FROM predictions WHERE entry_id IN ({marks})", ids):
            preds[p["entry_id"]].append(self._prediction(p, now))
        for c in self._q(f"SELECT * FROM capsules WHERE entry_id IN ({marks})", ids):
            caps[c["entry_id"]].append(self._capsule(c, now))
        out = []
        for r in rows:
            created = to_dt(r["created_at"])
            sealed = any(c["sealed"] for c in caps[r["id"]] if not c["is_review"] and not c["scheduled"])
            text = r["text"]
            meta = json.loads(r["meta"] or "{}")
            title = meta.get("title") if r["kind"] in DOCUMENT_KINDS else None
            if title:  # long documents travel as title + opening; the full body comes with entry()
                text = excerpt(split_document(text, title))
            if sealed:
                opens = next(c["deliver_at"] for c in caps[r["id"]] if c["sealed"] and not c["scheduled"])
                text = f"✉︎ Sealed letter to future you. Opens {fmt_day(to_date(opens))}."
            out.append({
                "id": r["id"],
                "created_at": r["created_at"],
                "ago": ago(created, now),
                "day": created.date().isoformat(),
                "text": text,
                "title": title,
                "sealed": sealed,
                "kind": r["kind"],
                "source": r["source"],
                "ref_id": r["ref_id"],
                "tags": sorted(tags[(r["id"], "tag")]),
                "people": sorted(tags[(r["id"], "person")]),
                "loops": loops[r["id"]],
                "predictions": preds[r["id"]],
                "capsules": [c for c in caps[r["id"]] if not c["sealed"] or c["is_review"] or c["scheduled"]],
                "starred": r["resurface_at"] is not None,
                "meta": meta,
            })
        return out

    def _loop(self, l, now: datetime) -> dict:
        today = now.date()
        due = to_date(l["due_at"]) if l["due_at"] else None
        return {
            "id": l["id"], "entry_id": l["entry_id"], "text": l["text"], "status": l["status"],
            "due_at": l["due_at"], "due_label": until(due, today) if due and l["status"] == "open" else None,
            "overdue": bool(due and due < today and l["status"] == "open"),
            "created_at": l["created_at"], "age": ago(to_dt(l["created_at"]), now) if l["created_at"] else None,
            "closed_at": l["closed_at"], "snoozed_until": l["snoozed_until"], "origin": l["origin"],
        }

    def _prediction(self, p, now: datetime) -> dict:
        today = now.date()
        rb = to_date(p["resolve_by"])
        return {
            "id": p["id"], "entry_id": p["entry_id"], "claim": p["claim"], "probability": p["probability"],
            "resolve_by": p["resolve_by"], "resolve_label": fmt_day(rb),
            "countdown": until(rb, today).replace("due ", "") if p["outcome"] is None else None,
            "due": p["outcome"] is None and rb <= today,
            "outcome": p["outcome"], "resolved_at": p["resolved_at"],
            "made": ago(to_dt(p["created_at"]), now) if p["created_at"] else None, "origin": p["origin"],
        }

    def _capsule(self, c, now: datetime) -> dict:
        today = now.date()
        d = to_date(c["deliver_at"])
        ready = c["opened_at"] is None and d <= today
        sealed = c["opened_at"] is None and d > today
        return {
            "id": c["id"], "entry_id": c["entry_id"], "deliver_at": c["deliver_at"],
            "opens_label": fmt_day(d), "opens_in": until(d, today).replace("due ", "") if sealed else None,
            "ready": ready, "sealed": sealed, "opened_at": c["opened_at"], "is_review": bool(c["is_review"]),
            "scheduled": c["origin"] == "scheduled",  # an entry you asked to have back on a date: never hidden
            "written": ago(to_dt(c["created_at"]), now) if c["created_at"] else None,
            "text": c["text"] if c["origin"] == "scheduled" or not sealed else None,
        }

    # ── capture ────────────────────────────────────────────────────────────
    def capture(self, text: str, source: str = "web", kind: str | None = None, ref_id: int | None = None,
                meta: dict | None = None, now: datetime | None = None, enrich: bool = True, log: bool = True) -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("empty capture")
        now = now or datetime.now()
        p = parse(text, now)
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO entries(created_at,text,kind,source,ref_id,meta) VALUES(?,?,?,?,?,?)",
                (iso(now), text, kind or p["kind"], source, ref_id, json.dumps(meta or {})))
            eid = cur.lastrowid
            self._attach(eid, p, now, origin="rules")
            if p["keep"]:
                self.db.execute("UPDATE entries SET resurface_at=?, resurface_interval=7 WHERE id=?",
                                (iso(now + timedelta(days=7)), eid))
            if log:
                self._event("capture", "entry", eid, {"source": source}, at=now)
            self.db.commit()
            entry = self._hydrate(self._q("SELECT * FROM entries WHERE id=?", (eid,)), now)[0]
            connections = self.connections(eid, k=3, now=now) if log else []
        if enrich and self.llm is not None:
            threading.Thread(target=self._enrich, args=(eid, text, now), daemon=True).start()
        return {"entry": entry, "noticed": self._noticed(entry), "connections": connections,
                "enriching": bool(enrich and self.llm is not None)}

    def import_document(self, title: str, body: str, created_at: datetime, key: str, kind: str = "article",
                        source: str = "import", tags: list[str] | None = None, meta: dict | None = None) -> int | None:
        """Add a finished piece of writing at its original date. Unlike capture(), the text is not parsed:
        a sentence like "we need to rethink money" in an essay is not a loop. Returns the new id, or None
        when an entry with the same key was imported before (so re-running an import is safe)."""
        title, body = (title or "").strip(), (body or "").strip()
        if not title or not body:
            raise ValueError("a document needs a title and a body")
        if kind not in DOCUMENT_KINDS | {"note"}:  # "note": an old note brought in from elsewhere, kept as it was
            raise ValueError(f"unknown document kind {kind}")
        with self.lock:
            if self._one("SELECT 1 FROM entries WHERE json_extract(meta,'$.import_key')=?", (key,)):
                return None
            m = dict(meta or {}, title=title, import_key=key)
            cur = self.db.execute(
                "INSERT INTO entries(created_at,text,kind,source,meta) VALUES(?,?,?,?,?)",
                (iso(created_at), f"{title}\n\n{body}", kind, source, json.dumps(m, ensure_ascii=False)))
            eid = cur.lastrowid
            self._tag(eid, tags)
            return eid

    def refresh_document(self, title: str, body: str, created_at: datetime, key: str,
                         tags: list[str] | None = None, meta: dict | None = None) -> bool:
        """Put a better copy of an imported document in place (say, after improving how text comes out of
        a PDF), keeping its id so links, reflections and seen-history still point at it. True if it changed."""
        title, body = (title or "").strip(), (body or "").strip()
        with self.lock:
            old = self._one("SELECT id, created_at, text, meta FROM entries WHERE json_extract(meta,'$.import_key')=?", (key,))
            if not old or not title or not body:
                return False
            m = dict(json.loads(old["meta"] or "{}"), **(meta or {}), title=title, import_key=key)
            new = (iso(created_at), f"{title}\n\n{body}", json.dumps(m, ensure_ascii=False))
            if new == (old["created_at"], old["text"], old["meta"]):
                return False
            self.db.execute("UPDATE entries SET created_at=?, text=?, meta=? WHERE id=?", (*new, old["id"]))
            self._tag(old["id"], tags)
            return True

    def amend_document(self, eid: int, append: str | None = None, meta: dict | None = None) -> None:
        """Add a line to a document and merge facts into its meta ("Finished in 2019."), keeping its date and id."""
        with self.lock:
            r = self._one("SELECT text, meta FROM entries WHERE id=?", (eid,))
            if not r:
                raise KeyError(f"no entry {eid}")
            text = r["text"] + (f"\n\n{append.strip()}" if append and append.strip() else "")
            m = dict(json.loads(r["meta"] or "{}"), **(meta or {}))
            self.db.execute("UPDATE entries SET text=?, meta=? WHERE id=?", (text, json.dumps(m, ensure_ascii=False), eid))

    def _tag(self, eid: int, tags: list[str] | None) -> None:
        for t in tags or []:
            t = re.sub(r"[^\w-]+", "-", t.strip().lower().lstrip("#")).strip("-")
            if t:
                self.db.execute("INSERT OR IGNORE INTO tags VALUES(?,?, 'tag')", (eid, t))

    def _attach(self, eid: int, p: dict, now: datetime, origin: str) -> None:
        ts = iso(now)
        for t in p.get("tags", []):
            self.db.execute("INSERT OR IGNORE INTO tags VALUES(?,?, 'tag')", (eid, t.lower().lstrip("#")))
        for t in p.get("people", []):
            self.db.execute("INSERT OR IGNORE INTO tags VALUES(?,?, 'person')", (eid, t.lower().lstrip("@")))
        for l in p.get("loops", []):
            self.db.execute("INSERT INTO loops(entry_id,text,due_at,created_at,touched_at,origin) VALUES(?,?,?,?,?,?)",
                            (eid, l["text"], l.get("due_at"), ts, ts, origin))
        for pr in p.get("predictions", []):
            self.db.execute("INSERT INTO predictions(entry_id,claim,probability,resolve_by,created_at,origin) "
                            "VALUES(?,?,?,?,?,?)", (eid, pr["claim"], pr["probability"], pr["resolve_by"], ts, origin))
        for c in p.get("capsules", []):
            self.db.execute("INSERT INTO capsules(entry_id,text,deliver_at,created_at,is_review,origin) "
                            "VALUES(?,?,?,?,?,?)", (eid, c["text"], c["deliver_at"], ts, int(c.get("is_review", 0)), origin))

    def _enrich(self, eid: int, text: str, now: datetime) -> None:
        """Background: ask the LLM for implicit structure and add whatever the rules missed."""
        try:
            extra = self.llm.enrich(text, now)
        except Exception as e:  # never let enrichment break capture
            with self.lock:
                self._event("enrich_failed", "entry", eid, {"error": str(e)[:300]})
                self.db.commit()
            return
        with self.lock:
            have_loops = [r["text"] for r in self._q("SELECT text FROM loops WHERE entry_id=?", (eid,))]
            have_preds = [r["claim"] for r in self._q("SELECT claim FROM predictions WHERE entry_id=?", (eid,))]
            new = {
                "tags": extra.get("tags", []), "people": extra.get("people", []),
                "loops": [l for l in extra.get("loops", []) if all(_overlap(l["text"], h) < 0.6 for h in have_loops)],
                "predictions": [p for p in extra.get("predictions", [])
                                if all(_overlap(p["claim"], h) < 0.6 for h in have_preds)],
                "capsules": [],
            }
            self._attach(eid, new, now, origin=getattr(self.llm, "origin", "claude"))
            if extra.get("summary"):
                meta = json.loads(self._one("SELECT meta FROM entries WHERE id=?", (eid,))["meta"] or "{}")
                meta["summary"] = extra["summary"]
                meta["summary_by"] = getattr(self.llm, "name", "Claude").split(" (")[0]
                self.db.execute("UPDATE entries SET meta=? WHERE id=?", (json.dumps(meta), eid))
            self._event("enriched", "entry", eid, {"loops": len(new["loops"]), "predictions": len(new["predictions"])})
            self.db.commit()

    @staticmethod
    def _noticed(entry: dict) -> list[str]:
        out = []
        for l in entry["loops"]:
            out.append(f"Open loop: {l['text']}" + (f" ({fmt_day(to_date(l['due_at']))})" if l["due_at"] else ""))
        for p in entry["predictions"]:
            out.append(f"Prediction: {round(p['probability'] * 100)}%, graded {p['resolve_label']}")
        for c in entry["capsules"]:
            if c["is_review"]:
                out.append(f"Decision review scheduled for {c['opens_label']}")
        if entry["sealed"]:
            out.append(f"Sealed until {entry['text'].split('Opens ')[-1].rstrip('.')}")
        if entry["starred"]:
            out.append("Will resurface in a week")
        if entry["people"]:
            out.append("People: " + ", ".join("@" + p for p in entry["people"]))
        return out

    # ── reading ────────────────────────────────────────────────────────────
    def entry(self, eid: int, now: datetime | None = None) -> dict | None:
        now = now or datetime.now()
        with self.lock:
            rows = self._q("SELECT * FROM entries WHERE id=?", (eid,))
            if not rows:
                return None
            e = self._hydrate(rows, now)[0]
            if e["title"]:
                e["body"] = split_document(rows[0]["text"], e["title"])
            e["editable"] = self.editable(rows[0]) and not e["sealed"]
            back = self._one("SELECT deliver_at FROM capsules WHERE entry_id=? AND origin='scheduled' AND opened_at IS NULL", (eid,))
            e["comes_back"] = {"on": back["deliver_at"], "label": fmt_day(to_date(back["deliver_at"])),
                               "in": until(to_date(back["deliver_at"]), now.date()).split(" · ")[0]} if back else None
            e["connections"] = [] if e["sealed"] else self.connections(eid, k=5, now=now)
            e["reflections"] = self._hydrate(self._q("SELECT * FROM entries WHERE ref_id=? ORDER BY created_at", (eid,)), now)
            if e["ref_id"]:
                parent = self._hydrate(self._q("SELECT * FROM entries WHERE id=?", (e["ref_id"],)), now)
                e["parent"] = parent[0] if parent else None
            return e

    def connections(self, eid: int, k: int = 3, now: datetime | None = None) -> list[dict]:
        """Related entries across time: text similarity plus shared tags and people."""
        now = now or datetime.now()
        idx = self.index(wait=False)
        with self.lock:
            mine = {(r["tag"], r["kind"]) for r in self._q("SELECT tag, kind FROM tags WHERE entry_id=?", (eid,))}
            mine = {m for m in mine if m[0] not in {"keep", "star"} | PRIVATE_TAGS}
            # a tag on a big share of everything (#books, #open-source-futures) says little about relatedness
            total = self._one("SELECT count(*) FROM entries")[0] or 1
            common = {r["tag"] for r in self._q("SELECT tag, count(*) n FROM tags GROUP BY tag HAVING n > ?",
                                                (max(20, total // 10),))}
            mine = {m for m in mine if m[0] not in common}
            scores = dict(idx.similar(eid, k=25)) if idx else {}
            if mine:
                where = " OR ".join("(tag=? AND kind=?)" for _ in mine)
                args = [x for m in mine for x in m]
                for r in self._q(f"SELECT entry_id, count(*) n FROM tags WHERE ({where}) AND entry_id != ? "
                                 f"GROUP BY entry_id ORDER BY entry_id DESC LIMIT 200", args + [eid]):
                    scores[r["entry_id"]] = scores.get(r["entry_id"], 0) + 0.12 * r["n"]
            sealed = self._sealed_ids(now.date())
            # long documents spread their words thin, so a real match between two of them scores lower
            kind = (self._one("SELECT kind FROM entries WHERE id=?", (eid,)) or ["note"])[0]
            floor = 0.08 if kind in DOCUMENT_KINDS else 0.18
            ranked = sorted(((i, s) for i, s in scores.items() if s >= floor and i not in sealed), key=lambda x: -x[1])[:k]
            if not ranked:
                return []
            rows = {r["id"]: r for r in self._q(
                f"SELECT * FROM entries WHERE id IN ({','.join('?' * len(ranked))})", [i for i, _ in ranked])}
            hyd = {e["id"]: e for e in self._hydrate(rows.values(), now)}
            return [dict(hyd[i], score=round(s, 3)) for i, s in ranked if i in hyd]

    def timeline(self, before: str | None = None, limit: int = 60, tag: str | None = None,
                 start: str | None = None, end: str | None = None, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        where, args = [], []
        if before:
            where.append("e.created_at < ?"); args.append(before)
        if start:
            where.append("e.created_at >= ?"); args.append(start)
        if end:
            where.append("e.created_at < ?"); args.append(end)
        join = ""
        if tag:
            kind = "person" if tag.startswith("@") else "tag"
            join = "JOIN tags t ON t.entry_id = e.id AND t.kind = ? AND t.tag = ?"
            args = [kind, tag.lstrip("#@").lower()] + args
        sql = (f"SELECT e.* FROM entries e {join} {'WHERE ' + ' AND '.join(where) if where else ''} "
               f"ORDER BY e.created_at DESC LIMIT ?")
        with self.lock:
            rows = self._q(sql, args + [limit])
            entries = self._hydrate(rows, now)
        return {"entries": entries, "next_before": entries[-1]["created_at"] if len(entries) == limit else None}

    # ── history: every entry, by year, month and day ───────────────────────
    HISTORY_KINDS = [("notes", "Notes"), ("article", "Articles"), ("clipping", "Clippings"), ("book", "Books"), ("report", "Reports"),
                     ("episode", "Podcasts"), ("chat", "Chats")]

    def _kind_where(self, kind: str | None) -> tuple[str, list]:
        if not kind or kind == "all":
            return "", []
        if kind == "notes":
            docs = sorted(DOCUMENT_KINDS)
            return f"kind NOT IN ({','.join('?' * len(docs))})", docs
        return "kind = ?", [kind]

    def history(self, kind: str | None = None) -> dict:
        """Counts by year → month → day (newest first), and which kinds there are to filter by."""
        cond, args = self._kind_where(kind)
        with self.lock:
            days = self.remember("days", kind or "all", ("entries",), lambda: self._q(
                f"SELECT substr(created_at,1,10) d, count(*) n FROM entries {'WHERE ' + cond if cond else ''} "
                "GROUP BY d ORDER BY d DESC", args))
            by_kind = {r["kind"]: r["n"] for r in self._q("SELECT kind, count(*) n FROM entries GROUP BY kind")}
        years: list[dict] = []
        for r in days:
            y, m = r["d"][:4], r["d"][:7]
            if not years or years[-1]["year"] != y:
                years.append({"year": y, "n": 0, "months": []})
            yr = years[-1]
            if not yr["months"] or yr["months"][-1]["month"] != m:
                yr["months"].append({"month": m, "label": dfmt(to_date(m + "-01"), "%B"), "n": 0, "days": []})
            mo = yr["months"][-1]
            mo["days"].append({"date": r["d"], "n": r["n"]})
            mo["n"] += r["n"]
            yr["n"] += r["n"]
        notes = sum(n for k, n in by_kind.items() if k not in DOCUMENT_KINDS)
        kinds = [{"key": "all", "label": "Everything", "n": sum(by_kind.values())}]
        kinds += [{"key": k, "label": label, "n": notes if k == "notes" else by_kind.get(k, 0)}
                  for k, label in self.HISTORY_KINDS if (notes if k == "notes" else by_kind.get(k, 0))]
        return {"kind": kind or "all", "kinds": kinds, "years": years}

    def history_day(self, d: str, kind: str | None = None, now: datetime | None = None) -> dict:
        """One day's entries, oldest first, kept short: enough to recognise one and open it."""
        now = now or datetime.now()
        to_date(d)  # a bad date raises ValueError
        cond, args = self._kind_where(kind)
        with self.lock:
            rows = self._q(f"SELECT * FROM entries WHERE substr(created_at,1,10) = ? {'AND ' + cond if cond else ''} "
                           "ORDER BY created_at LIMIT 300", [d] + args)
            entries = self._hydrate(rows, now)
        return {"date": d, "label": dfmt(to_date(d), "%A %-d %B %Y"),
                "entries": [{"id": e["id"], "kind": e["kind"], "time": e["created_at"][11:16],
                             "title": e.get("title") or "", "text": excerpt(e["text"], 120) if not e.get("title") else "",
                             "sealed": bool(e.get("sealed"))} for e in entries]}

    def activity(self, days: int = 371, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now()
        start = (now.date() - timedelta(days=days - 1)).isoformat()
        with self.lock:
            counts = {r["d"]: r["n"] for r in self._q(
                "SELECT substr(created_at,1,10) d, count(*) n FROM entries WHERE created_at >= ? GROUP BY d", (start,))}
        return [{"date": (now.date() - timedelta(days=days - 1 - i)).isoformat(),
                 "count": counts.get((now.date() - timedelta(days=days - 1 - i)).isoformat(), 0)} for i in range(days)]

    # ── the time engine: today ─────────────────────────────────────────────
    def today(self, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        td = now.date()
        tds = td.isoformat()
        with self.lock:
            ahead: list[dict] = []
            for c in self._q("SELECT c.*, e.created_at written FROM capsules c JOIN entries e ON e.id=c.entry_id "
                             "WHERE c.opened_at IS NULL AND c.deliver_at <= ? ORDER BY c.deliver_at", (tds,)):
                cap = self._capsule(c, now)
                ahead.append({"type": "capsule", "id": c["id"], "entry_id": c["entry_id"], "is_review": cap["is_review"],
                              "scheduled": cap["scheduled"],
                              "title": "Back, as you asked" if cap["scheduled"] else "Decision review" if cap["is_review"] else "A letter from past you",
                              "context": f"Written {ago(to_dt(c['written']), now)}, on {fmt_day(to_dt(c['written']).date())}",
                              "text": c["text"]})
            for p in self._q("SELECT * FROM predictions WHERE outcome IS NULL AND resolve_by <= ? ORDER BY resolve_by", (tds,)):
                pr = self._prediction(p, now)
                ahead.append({"type": "grade", "id": p["id"], "entry_id": p["entry_id"], "title": "Time to grade a prediction",
                              "context": f"You said {round(p['probability'] * 100)}%, {pr['made']}",
                              "text": p["claim"], "probability": p["probability"]})
            for l in self._q("SELECT * FROM loops WHERE status='open' AND ((due_at IS NOT NULL AND due_at <= ?) "
                             "OR (snoozed_until IS NOT NULL AND snoozed_until <= ?)) "
                             "AND (snoozed_until IS NULL OR snoozed_until <= ?) ORDER BY due_at", (tds, tds, tds)):
                lp = self._loop(l, now)
                ahead.append({"type": "loop", "id": l["id"], "entry_id": l["entry_id"],
                              "title": "Overdue" if lp["overdue"] else "Due today",
                              "context": lp["due_label"] or "back from snooze", "text": l["text"], "overdue": lp["overdue"]})
            soon_end = (td + timedelta(days=7)).isoformat()
            upcoming = [{"type": "loop", "id": l["id"], "text": l["text"], "when": until(to_date(l["due_at"]), td)}
                        for l in self._q("SELECT * FROM loops WHERE status='open' AND due_at > ? AND due_at <= ? "
                                         "AND (snoozed_until IS NULL OR snoozed_until <= ?) ORDER BY due_at",
                                         (tds, soon_end, tds))]
            upcoming += [{"type": "prediction", "id": p["id"], "text": p["claim"],
                          "when": "graded " + until(to_date(p["resolve_by"]), td)}
                         for p in self._q("SELECT * FROM predictions WHERE outcome IS NULL AND resolve_by > ? AND resolve_by <= ?",
                                          (tds, (td + timedelta(days=14)).isoformat()))]
            upcoming += [{"type": "capsule", "id": c["id"],
                          "text": ("Back: " + _short(c["text"])) if c["origin"] == "scheduled" else "Decision review" if c["is_review"] else "Sealed letter",
                          "when": "opens " + until(to_date(c["deliver_at"]), td)}
                         for c in self._q("SELECT * FROM capsules WHERE opened_at IS NULL AND deliver_at > ? AND deliver_at <= ?",
                                          (tds, soon_end))]

            behind = self._echoes(now)
            behind += self._resurfacing(now)
            for l in self._q("SELECT * FROM loops WHERE status='open' AND due_at IS NULL AND touched_at < ? "
                             "AND (snoozed_until IS NULL OR snoozed_until <= ?) ORDER BY touched_at LIMIT 2",
                             (iso(now - timedelta(days=21)), tds)):
                behind.append({"type": "stale", "id": l["id"], "entry_id": l["entry_id"], "title": "Still care about this?",
                               "context": f"Open since {ago(to_dt(l['created_at']), now)}, untouched", "text": l["text"]})

            question = self.question(now)
            stats = self.stats(now)
        from . import podcasts, reading  # here, not at the top: they import this module
        listen = podcasts.waiting(self, now)
        deck = reading.deck(self, now)
        threads = reading.threads(self, now)
        pile = reading.pile(self, now)
        from . import inbox, prompts
        start, waiting = inbox.welcome(self), inbox.summary(self)
        hour = now.hour
        return {
            "date": tds, "date_label": dfmt(now, "%A, %-d %B"),
            "greeting": "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening",
            "order": "ahead_first" if hour < 14 else "behind_first",
            "ahead": ahead, "upcoming": upcoming, "behind": behind, "question": question, "stats": stats,
            "listen": listen, "deck": deck, "threads": threads, "pile": pile,
            "welcome": start, "inbox": waiting, "prompts": prompts.today(now),
        }

    def _echoes(self, now: datetime) -> list[dict]:
        td = now.date()
        sealed = self._sealed_ids(td)
        private = {r["entry_id"] for r in self._q(
            f"SELECT entry_id FROM tags WHERE tag IN ({','.join('?' * len(PRIVATE_TAGS))})", list(PRIVATE_TAGS))}
        out = []
        offsets = [("week", 1, td - timedelta(days=7)), ("month", 1, _add_months(td, -1)),
                   ("month", 3, _add_months(td, -3)), ("month", 6, _add_months(td, -6)),
                   ("year", 1, _add_months(td, -12)), ("year", 2, _add_months(td, -24))]
        for unit, n, target in offsets:
            window = 0 if unit == "week" else 3
            found = []
            for delta in sorted(range(-window, window + 1), key=abs):
                d = (target + timedelta(days=delta)).isoformat()
                rows = [r for r in self._q("SELECT * FROM entries WHERE created_at >= ? AND created_at < ? "
                                           "AND kind NOT IN ('answer') ORDER BY length(text) DESC, id",
                                           (d, (target + timedelta(days=delta + 1)).isoformat()))
                        if r["id"] not in sealed and r["id"] not in private]
                if rows:
                    found, hit = rows[:2], target + timedelta(days=delta)
                    break
            if not found:
                continue
            exact = hit == target
            word = {"week": "One week", "month": f"{['', 'One', 'Two', 'Three', '', '', 'Six'][n]} month{'s' if n > 1 else ''}",
                    "year": "One year" if n == 1 else "Two years"}[unit]
            out.append({"type": "echo", "title": f"{word} ago{' today' if exact else ''}",
                        "context": fmt_day(hit) if not exact else dfmt(hit, "%A %-d %B %Y"),
                        "entries": self._hydrate(found, now)})
        deep = self.remember("deep echo", td, ("entries", "tags", "capsules"), lambda: self._deep_echo(td, sealed | private))
        if deep:
            out.append(dict(deep, entries=self._hydrate(deep["entries"], now)))
        return out

    def _deep_echo(self, td: date, skip: set[int]) -> dict | None:
        """Further back than two years: the nearest anniversary within three days, any year."""
        days = defaultdict(list)  # (days off the anniversary, years ago) -> the days that far off
        for r in self._q("SELECT DISTINCT substr(created_at,1,10) d FROM entries WHERE created_at < ?",
                         (_add_months(td, -30).isoformat(),)):
            d = to_date(r["d"])
            years = round((td - d).days / 365.25)
            if years < 3:
                continue
            delta = (_add_months(d, 12 * years) - td).days
            if abs(delta) <= 3:
                days[(abs(delta), years)].append(d)
        best = None
        for rank in sorted(days):  # the nearest anniversary with something to show, longest first
            rows = [r for d in days[rank] for r in self._q(
                "SELECT * FROM entries WHERE created_at >= ? AND created_at < ? AND kind NOT IN ('answer')",
                (d.isoformat(), (d + timedelta(days=1)).isoformat())) if r["id"] not in skip]
            if rows:
                rows.sort(key=lambda r: (-len(r["text"]), r["id"]))
                hit = to_date(rows[0]["created_at"])
                best = (rank, hit, [r for r in rows if to_date(r["created_at"]) == hit][:2])
                break
        if not best:
            return None
        (gap, years), hit, rows = best
        word = NUM_WORDS[years].capitalize() if years < len(NUM_WORDS) else str(years)
        return {"type": "echo", "title": f"{word} years ago{' today' if gap == 0 else ' this week'}",
                "context": dfmt(hit, "%A %-d %B %Y"), "entries": rows}

    def _resurfacing(self, now: datetime) -> list[dict]:
        td = now.date()
        out = []
        for r in self._q("SELECT * FROM entries WHERE resurface_at IS NOT NULL AND resurface_at <= ? "
                         "ORDER BY resurface_at LIMIT 2", (iso(now),)):
            e = self._hydrate([r], now)[0]
            out.append({"type": "resurface", "id": r["id"], "title": "You asked to see this again",
                        "context": f"Saved {e['ago']}", "entry": e})
        if out or self.kv_get(f"gem_done:{td.isoformat()}"):
            return out
        # A forgotten gem: an older entry you never revisited, weighted toward what's on your mind now.
        recent_tags = Counter(r["tag"] for r in self._q(
            "SELECT t.tag FROM tags t JOIN entries e ON e.id=t.entry_id WHERE e.created_at >= ?",
            (iso(now - timedelta(days=14)),)))
        sealed = self._sealed_ids(td)
        cands = self.remember("old notes", td, ("entries", "tags"), lambda: self._q(
            "SELECT id, kind FROM entries WHERE +created_at < ? AND last_resurfaced IS NULL AND length(text) > 60 "
            "AND kind IN ('note','link','decision','answer','reflection','article','book') "
            "AND id NOT IN (SELECT entry_id FROM tags WHERE tag IN ('private','noresurface')) ORDER BY created_at, id",
            ((td - timedelta(days=45)).isoformat(),)))
        cands = [c for c in cands if c["id"] not in sealed]
        if not cands:
            return out
        tag_map = defaultdict(list)
        for t in self._q(f"SELECT entry_id, tag FROM tags WHERE entry_id IN ({','.join('?' * len(cands))})",
                         [c["id"] for c in cands]):
            tag_map[t["entry_id"]].append(t["tag"])
        rng = random.Random(td.toordinal())  # same gem all day
        weights = [1 + 3 * sum(recent_tags.get(t, 0) > 0 for t in tag_map[c["id"]]) for c in cands]
        pick = rng.choices(cands, weights=weights, k=1)[0]
        e = self._hydrate(self._q("SELECT * FROM entries WHERE id=?", (pick["id"],)), now)[0]
        why = [t for t in tag_map[pick["id"]] if recent_tags.get(t)]
        out.append({"type": "gem", "id": pick["id"],
                    "title": "A book you were reading" if pick["kind"] == "book" else "A forgotten note",
                    "context": f"From {e['ago']}" + (f" · you've been writing about #{why[0]} again" if why else ""),
                    "entry": e})
        return out

    def question(self, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        td = now.date()
        key = f"question:{td.isoformat()}"
        q = self.kv_get(key)
        if not q:
            q = self._make_question(now)
            self.kv_set(key, q)
            self.db.commit()
        ans = self._one("SELECT id, text FROM entries WHERE kind='answer' AND json_extract(meta,'$.question_date')=? "
                        "ORDER BY id DESC LIMIT 1", (td.isoformat(),))
        return {"text": q, "date": td.isoformat(), "answered": bool(ans),
                "answer": ans["text"] if ans else None, "answer_id": ans["id"] if ans else None}

    def _make_question(self, now: datetime) -> str:
        week_ago, month_ago = iso(now - timedelta(days=7)), iso(now - timedelta(days=35))
        tag_week = Counter({r["tag"]: r["n"] for r in self._q(
            "SELECT t.tag, count(*) n FROM tags t JOIN entries e ON e.id=t.entry_id WHERE t.kind='tag' "
            "AND e.created_at >= ? AND t.tag NOT IN ('keep','star','private') GROUP BY t.tag", (week_ago,))})
        tag_base = Counter({r["tag"]: r["n"] for r in self._q(
            "SELECT t.tag, count(*) n FROM tags t JOIN entries e ON e.id=t.entry_id WHERE t.kind='tag' "
            "AND e.created_at >= ? AND e.created_at < ? GROUP BY t.tag", (month_ago, week_ago))})
        options = []
        for tag, n in tag_week.most_common(3):
            if n >= 3 and n >= 2 * (tag_base.get(tag, 0) / 4 + 0.5):
                options.append(f"You've written about #{tag} {n} times this week, more than usual. What's pulling you there?")
        for r in self._q("SELECT t.tag, count(*) n FROM tags t JOIN entries e ON e.id=t.entry_id WHERE t.kind='person' "
                         "AND e.created_at >= ? GROUP BY t.tag HAVING n >= 3 ORDER BY n DESC LIMIT 1", (week_ago,)):
            options.append(f"@{r['tag']} has come up {r['n']} times this week. Is there something you want to say to them, or do for them?")
        closed = self._one("SELECT count(*) n FROM loops WHERE status='done' AND closed_at >= ?", (week_ago,))["n"]
        if closed >= 3:
            options.append(f"You closed {closed} loops this week. Which one actually mattered?")
        overdue = self._one("SELECT count(*) n FROM loops WHERE status='open' AND due_at < ?", (now.date().isoformat(),))["n"]
        if overdue >= 4:
            options.append(f"{overdue} loops are overdue. Which one could you let go of entirely?")
        weekday_q = WEEKDAY_QUESTIONS[now.weekday()]
        if options and now.date().toordinal() % 3 != 0:
            return options[now.date().toordinal() % len(options)]
        return weekday_q

    def answer_question(self, text: str, source: str = "web", now: datetime | None = None) -> dict:
        now = now or datetime.now()
        q = self.question(now)
        res = self.capture(text, source=source, kind="answer", now=now,
                           meta={"question": q["text"], "question_date": q["date"]})
        with self.lock:
            self._event("question_answered", "entry", res["entry"]["id"], at=now)
            self.db.commit()
        return res

    def stats(self, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        td = now.date()
        with self.lock:
            active = self._one("SELECT count(DISTINCT substr(created_at,1,10)) n FROM entries WHERE created_at >= ?",
                               ((td - timedelta(days=13)).isoformat(),))["n"]
            res = {
                "captures_today": self._one("SELECT count(*) n FROM entries WHERE substr(created_at,1,10)=?", (td.isoformat(),))["n"],
                "captures_week": self._one("SELECT count(*) n FROM entries WHERE created_at >= ?", (iso(now - timedelta(days=7)),))["n"],
                "active_days_14": active,
                "open_loops": self._one("SELECT count(*) n FROM loops WHERE status='open'")["n"],
                "loops_closed_week": self._one("SELECT count(*) n FROM loops WHERE status='done' AND closed_at >= ?",
                                               (iso(now - timedelta(days=7)),))["n"],
                "total_entries": self._one("SELECT count(*) n FROM entries")["n"],
                "first_entry": (self._one("SELECT min(created_at) m FROM entries")["m"] or "")[:10] or None,
            }
            res["calibration"] = self._calibration()["brier"]
        return res

    # ── looking ahead ──────────────────────────────────────────────────────
    def horizon(self, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        td = now.date()
        tds = td.isoformat()
        groups = {"overdue": [], "today": [], "week": [], "later": [], "someday": [], "snoozed": []}
        with self.lock:
            for l in self._q("SELECT * FROM loops WHERE status='open' ORDER BY due_at IS NULL, due_at, created_at DESC"):
                lp = self._loop(l, now)
                if l["snoozed_until"] and l["snoozed_until"] > tds:
                    lp["snooze_label"] = "until " + fmt_day(to_date(l["snoozed_until"]))
                    groups["snoozed"].append(lp)
                elif not l["due_at"]:
                    groups["someday"].append(lp)
                elif l["due_at"] < tds:
                    groups["overdue"].append(lp)
                elif l["due_at"] == tds:
                    groups["today"].append(lp)
                elif l["due_at"] <= (td + timedelta(days=7)).isoformat():
                    groups["week"].append(lp)
                else:
                    groups["later"].append(lp)
            preds = [self._prediction(p, now) for p in self._q(
                "SELECT * FROM predictions WHERE outcome IS NULL ORDER BY resolve_by")]
            caps = [self._capsule(c, now) for c in self._q(
                "SELECT * FROM capsules WHERE opened_at IS NULL ORDER BY deliver_at")]
            closed = [self._loop(l, now) for l in self._q(
                "SELECT * FROM loops WHERE status='done' AND closed_at >= ? ORDER BY closed_at DESC LIMIT 12",
                (iso(now - timedelta(days=7)),))]
        return {"loops": groups, "predictions": preds, "capsules": caps, "closed_recently": closed}

    # ── actions ────────────────────────────────────────────────────────────
    def act_loop(self, lid: int, action: str, days: int | None = None, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        td = now.date()
        with self.lock:
            if not self._one("SELECT id FROM loops WHERE id=?", (lid,)):
                raise KeyError(f"no loop {lid}")
            if action == "done":
                self.db.execute("UPDATE loops SET status='done', closed_at=?, snoozed_until=NULL WHERE id=?", (iso(now), lid))
            elif action == "drop":
                self.db.execute("UPDATE loops SET status='dropped', closed_at=?, snoozed_until=NULL WHERE id=?", (iso(now), lid))
            elif action == "snooze":
                self.db.execute("UPDATE loops SET snoozed_until=?, touched_at=? WHERE id=?",
                                ((td + timedelta(days=days or 1)).isoformat(), iso(now), lid))
            elif action == "touch":
                self.db.execute("UPDATE loops SET touched_at=? WHERE id=?", (iso(now), lid))
            elif action == "reopen":
                self.db.execute("UPDATE loops SET status='open', closed_at=NULL WHERE id=?", (lid,))
            else:
                raise ValueError(f"unknown loop action {action}")
            self._event(f"loop_{action}", "loop", lid, at=now)
            self.db.commit()
            return self._loop(self._one("SELECT * FROM loops WHERE id=?", (lid,)), now)

    def resolve_prediction(self, pid: int, outcome: bool | None, now: datetime | None = None) -> dict:
        """outcome True/False grades it; None voids it (ambiguous, excluded from calibration)."""
        now = now or datetime.now()
        with self.lock:
            p = self._one("SELECT * FROM predictions WHERE id=?", (pid,))
            if not p:
                raise KeyError(f"no prediction {pid}")
            val = -1 if outcome is None else int(bool(outcome))
            self.db.execute("UPDATE predictions SET outcome=?, resolved_at=? WHERE id=?", (val, iso(now), pid))
            self._event("prediction_resolved", "prediction", pid, {"outcome": val}, at=now)
            self.db.commit()
            cal = self._calibration()
        prob = p["probability"]
        if val == -1:
            msg = "Voided. It won't count toward your calibration."
        else:
            brier = (prob - val) ** 2
            verdict = "Well called." if brier < 0.1 else "Fair." if brier < 0.25 else "Missed. That's useful data."
            msg = f"You said {round(prob * 100)}% and it {'happened' if val else 'did not happen'}. Brier {brier:.2f}: {verdict}"
        return {"message": msg, "calibration": cal}

    def open_capsule(self, cid: int, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        with self.lock:
            c = self._one("SELECT * FROM capsules WHERE id=?", (cid,))
            if not c:
                raise KeyError(f"no capsule {cid}")
            if to_date(c["deliver_at"]) > now.date():
                raise PermissionError("still sealed")
            if not c["opened_at"]:
                self.db.execute("UPDATE capsules SET opened_at=? WHERE id=?", (iso(now), cid))
                self._event("capsule_opened", "capsule", cid, at=now)
                self.db.commit()
            return self._capsule(self._one("SELECT * FROM capsules WHERE id=?", (cid,)), now)

    # ── changing what you wrote ────────────────────────────────────────────
    def editable(self, r) -> bool:
        """Your own notes can be edited; imported documents (articles, books, reports…) can't."""
        return r["kind"] not in DOCUMENT_KINDS

    def edit(self, eid: int, text: str, now: datetime | None = None) -> dict:
        """Rewrite a note. Memodr reads it again: a promise, prediction or letter you add is picked up, one you
        take out goes. Ones already done, graded or opened stay as they were, and ones whose words didn't
        change keep their dates. The note keeps the day it was written."""
        now = now or datetime.now()
        text = (text or "").strip()
        if not text:
            raise ValueError("a note can't be empty")
        p = parse(text, now)
        with self.lock:
            r = self._one("SELECT * FROM entries WHERE id=?", (eid,))
            if not r:
                raise KeyError(f"no entry {eid}")
            if not self.editable(r):
                raise ValueError("imported writing can't be edited here: add a reflection instead")
            if eid in self._sealed_ids(now.date()):
                raise PermissionError("still sealed")
            kind = r["kind"] if r["kind"] in ("reflection",) or r["ref_id"] else p["kind"]
            self.db.execute("UPDATE entries SET text=?, kind=? WHERE id=?", (text, kind, eid))
            self.db.execute("DELETE FROM tags WHERE entry_id=?", (eid,))
            keep_loops = {x["text"]: x["id"] for x in self._q(
                "SELECT id, text FROM loops WHERE entry_id=? AND status='open' AND origin='rules'", (eid,))}
            keep_preds = {x["claim"]: x["id"] for x in self._q(
                "SELECT id, claim FROM predictions WHERE entry_id=? AND outcome IS NULL AND origin='rules'", (eid,))}
            keep_caps = {x["text"]: x["id"] for x in self._q(
                "SELECT id, text FROM capsules WHERE entry_id=? AND opened_at IS NULL AND origin='rules'", (eid,))}
            new = dict(p, loops=[l for l in p["loops"] if not keep_loops.pop(l["text"], None)],
                       predictions=[x for x in p["predictions"] if not keep_preds.pop(x["claim"], None)],
                       capsules=[c for c in p["capsules"] if not keep_caps.pop(c["text"], None)])
            for table, gone in (("loops", keep_loops), ("predictions", keep_preds), ("capsules", keep_caps)):
                for i in gone.values():  # taken out of the note
                    self.db.execute(f"DELETE FROM {table} WHERE id=?", (i,))
            self._attach(eid, new, now, origin="rules")
            self.db.execute("UPDATE capsules SET text=? WHERE entry_id=? AND origin='scheduled' AND opened_at IS NULL",
                            (text, eid))
            self._event("edit", "entry", eid, at=now)
            self.db.commit()
            entry = self._hydrate(self._q("SELECT * FROM entries WHERE id=?", (eid,)), now)[0]
        return {"entry": entry, "noticed": self._noticed(entry), "message": "Saved."}

    def schedule(self, eid: int, on: str | None, now: datetime | None = None) -> dict:
        """Have an entry come back on a date (YYYY-MM-DD), in Looking ahead. One date per entry: a new date
        replaces the old one, and on=None cancels it."""
        now = now or datetime.now()
        with self.lock:
            r = self._one("SELECT * FROM entries WHERE id=?", (eid,))
            if not r:
                raise KeyError(f"no entry {eid}")
            self.db.execute("DELETE FROM capsules WHERE entry_id=? AND origin='scheduled' AND opened_at IS NULL", (eid,))
            if on:
                d = date.fromisoformat(str(on)[:10])
                if d <= now.date():
                    raise ValueError("pick a day after today")
                meta = json.loads(r["meta"] or "{}")
                text = meta.get("title") or r["text"] if r["kind"] in DOCUMENT_KINDS else r["text"]
                self.db.execute("INSERT INTO capsules(entry_id,text,deliver_at,created_at,is_review,origin) "
                                "VALUES(?,?,?,?,0,'scheduled')", (eid, text, d.isoformat(), iso(now)))
                msg = f"It comes back {until(d, now.date()).split(' · ')[0]}, on {fmt_day(d)}."
            else:
                msg = "It won't come back on a date."
            self._event("schedule", "entry", eid, {"on": on}, at=now)
            self.db.commit()
        return {"message": msg, "on": on}

    def resurface(self, eid: int, action: str, now: datetime | None = None) -> dict:
        """keep → come back later (interval doubles); enough → stop; star/unstar from anywhere."""
        now = now or datetime.now()
        with self.lock:
            r = self._one("SELECT * FROM entries WHERE id=?", (eid,))
            if not r:
                raise KeyError(f"no entry {eid}")
            if action in ("keep", "star"):
                interval = 7 if action == "star" or not r["resurface_interval"] else min(r["resurface_interval"] * 2, 365)
                self.db.execute("UPDATE entries SET resurface_at=?, resurface_interval=?, last_resurfaced=? WHERE id=?",
                                (iso(now + timedelta(days=interval)), interval,
                                 iso(now) if action == "keep" else r["last_resurfaced"], eid))
                msg = f"Coming back in {interval} days."
            elif action in ("enough", "unstar"):
                self.db.execute("UPDATE entries SET resurface_at=NULL, resurface_interval=NULL, last_resurfaced=? WHERE id=?",
                                (iso(now), eid))
                msg = "Okay, it won't come back on its own."
            else:
                raise ValueError(f"unknown resurface action {action}")
            if action in ("keep", "enough"):
                self.kv_set(f"gem_done:{now.date().isoformat()}", True)
            self._event(f"resurface_{action}", "entry", eid, at=now)
            self.db.commit()
        return {"message": msg}

    # ── recall ─────────────────────────────────────────────────────────────
    def search(self, q: str, limit: int = 20, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now()
        q = (q or "").strip()
        if not q:
            return []
        filters = re.findall(r"[#@][\w-]+", q)
        text_q = re.sub(r"[#@][\w-]+", " ", q).strip()

        def look() -> dict[int, float]:
            found = dict(self.index().search(text_q, k=limit * 3))
            for i in self.per_entry("phrase", text_q, "text LIKE ?", (f"%{text_q}%",), lambda r: True, limit=200):
                found[i] = found.get(i, 0) + 0.35
            return found
        scores = dict(self.remember("search", (text_q, limit), ("entries",), look)) if text_q else {}
        with self.lock:
            for f in filters:
                kind = "person" if f[0] == "@" else "tag"
                ids = {r["entry_id"] for r in self._q("SELECT entry_id FROM tags WHERE kind=? AND tag=?", (kind, f[1:].lower()))}
                if text_q:
                    scores = {i: s + 0.2 for i, s in scores.items() if i in ids}
                else:
                    for i in ids:
                        scores[i] = scores.get(i, 0) + 1
            sealed = self._sealed_ids(now.date())
            ranked = sorted(((i, s) for i, s in scores.items() if i not in sealed), key=lambda x: -x[1])[:limit]
            if not ranked:
                return []
            rows = self._q(f"SELECT * FROM entries WHERE id IN ({','.join('?' * len(ranked))})", [i for i, _ in ranked])
            hyd = {e["id"]: e for e in self._hydrate(rows, now)}
        if not text_q:  # pure tag filter: newest first
            return sorted(hyd.values(), key=lambda e: e["created_at"], reverse=True)
        return [dict(hyd[i], score=round(s, 3)) for i, s in ranked if i in hyd]

    def period_from_text(self, q: str, now: datetime) -> tuple[date, date, str] | None:
        t = q.lower()
        td = now.date()
        if "yesterday" in t:
            d = td - timedelta(days=1)
            return d, d, "yesterday"
        if re.search(r"\b(this|past|last)\s+week\b", t):
            return td - timedelta(days=7), td, "the past week"
        m = re.search(r"\b(?:one|a|1)\s+year\s+ago\b", t)
        if m:
            d = _add_months(td, -12)
            return d - timedelta(days=3), d + timedelta(days=3), "around this time last year"
        m = re.search(r"\b(\d+|two|three|six)\s+months?\s+ago\b", t)
        if m:
            n = {"two": 2, "three": 3, "six": 6}.get(m[1]) or int(m[1])
            d = _add_months(td, -n)
            return d - timedelta(days=7), d + timedelta(days=7), f"around {n} months ago"
        if re.search(r"\blast\s+month\b", t):
            first = _add_months(td.replace(day=1), -1)
            return first, td.replace(day=1) - timedelta(days=1), first.strftime("%B")
        if re.search(r"\bthis\s+month\b", t):
            return td.replace(day=1), td, "this month"
        if re.search(r"\blast\s+year\b", t):
            return date(td.year - 1, 1, 1), date(td.year - 1, 12, 31), str(td.year - 1)
        if re.search(r"\bthis\s+year\b", t):
            return date(td.year, 1, 1), td, str(td.year)
        months = ["january", "february", "march", "april", "may", "june", "july", "august",
                  "september", "october", "november", "december"]
        m = re.search(r"\b(?:in|during|from|around|back in)\s+(" + "|".join(months) + r")(?:\s+(\d{4}))?\b", t)
        if m:
            mi = months.index(m[1]) + 1
            y = int(m[2]) if m[2] else (td.year if mi <= td.month else td.year - 1)
            first = date(y, mi, 1)
            return first, _add_months(first, 1) - timedelta(days=1), first.strftime("%B %Y")
        return None

    def ask(self, q: str, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        period = self.period_from_text(q, now)
        subject = topics.subject_of(q)
        if subject and not period:  # "what do I have on X?": everything on it, grouped, with ways to narrow
            t = topics.find(self, subject, now=now)
            return {"topic": t, "answer": t["summary"], "sources": [], "mode": t["mode"], "period": None, "by": t["by"]}
        topic = re.sub(r"\b(what|when|who|did|do|i|my|me|was|were|about|say|said|think|thought|happened|"
                       r"in|on|the|a|last|this|past|week|month|year|ago|one|yesterday|have|has|been|"
                       r"january|february|march|april|may|june|july|august|september|october|november|december|\d+)\b",
                       " ", q.lower(), flags=re.I)
        topic = re.sub(r"[^\w#@ -]", " ", topic).strip()
        self.index()  # wait for it here if it's being built, not while holding up everything else
        with self.lock:
            if period:
                start, end, label = period
                rows = self._q("SELECT * FROM entries WHERE substr(created_at,1,10) BETWEEN ? AND ? "
                               "AND kind != 'capsule' ORDER BY created_at", (start.isoformat(), end.isoformat()))
                sources = self._hydrate(rows, now)
                if topic and len(topic) > 2:
                    hits = {e["id"] for e in self.search(topic, limit=50, now=now)}
                    focused = [e for e in sources if e["id"] in hits]
                    sources = focused or sources
                sources = sources[:25]
            else:
                label = None
                sources = self.search(topic if len(topic) > 2 else q, limit=12, now=now)
        mode = "offline"
        answer = None
        if self.llm is not None and sources:
            try:
                answer = self.llm.answer(q, sources, now, period_label=label)
                mode = "ai"
            except Exception as e:
                answer = None
                mode = f"offline ({getattr(self.llm, 'name', 'AI')} unavailable: {str(e)[:80]})"
        if answer is None:
            answer = self._offline_answer(q, sources, label)
        with self.lock:
            self._event("ask", data={"q": q[:200], "n": len(sources)})
            self.db.commit()
        return {"answer": answer, "sources": sources, "mode": mode, "period": label,
                "by": getattr(self.llm, "name", None) if mode == "ai" else None}

    @staticmethod
    def _offline_answer(q: str, sources: list[dict], label: str | None) -> str:
        if not sources:
            return "Nothing in your brain matches that yet. Try different words, a #tag or an @person."
        tags = Counter(t for e in sources for t in e["tags"] if t not in ("keep", "star"))
        if len(sources) > 3:  # a tag on every source (e.g. an import's collection tag) says nothing
            tags = Counter({t: n for t, n in tags.items() if n < len(sources)})
        people = Counter(p for e in sources for p in e["people"])
        open_loops = [l["text"] for e in sources for l in e["loops"] if l["status"] == "open"]
        days = sorted(e["day"] for e in sources)
        first, last = days[0], days[-1]
        lines = []
        if label:
            lines.append(f"{len(sources)} entr{'y' if len(sources) == 1 else 'ies'} from {label}.")
        else:
            lines.append(f"Found {len(sources)} related entr{'y' if len(sources) == 1 else 'ies'}"
                         + (f", from {first} to {last}." if first != last else f" on {first}."))
        if tags:
            lines.append("Recurring themes: " + ", ".join(f"#{t}" for t, _ in tags.most_common(4)) + ".")
        if people:
            lines.append("People involved: " + ", ".join(f"@{p}" for p, _ in people.most_common(4)) + ".")
        if open_loops:
            lines.append(f"{len(open_loops)} of these still have open loops, e.g. “{open_loops[0]}”.")
        return " ".join(lines)

    # ── insights ───────────────────────────────────────────────────────────
    def _calibration(self) -> dict:
        rows = self._q("SELECT probability p, outcome o FROM predictions WHERE outcome IN (0,1)")
        if not rows:
            return {"n": 0, "brier": None, "buckets": [], "hit_rate": None}
        brier = sum((r["p"] - r["o"]) ** 2 for r in rows) / len(rows)
        buckets = defaultdict(list)
        for r in rows:
            buckets[min(int(r["p"] * 10), 9)].append(r)
        out = []
        for b in sorted(buckets):
            rs = buckets[b]
            out.append({"range": f"{b * 10}–{b * 10 + 10}%", "mean_p": round(sum(r["p"] for r in rs) / len(rs), 3),
                        "freq": round(sum(r["o"] for r in rs) / len(rs), 3), "n": len(rs)})
        hits = sum(1 for r in rows if (r["p"] >= 0.5) == bool(r["o"]))
        return {"n": len(rows), "brier": round(brier, 3), "buckets": out, "hit_rate": round(hits / len(rows), 2)}

    def insights(self, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        td = now.date()
        with self.lock:
            cal = self._calibration()
            hi = [b for b in cal["buckets"] if b["mean_p"] >= 0.7]
            if cal["n"] >= 5 and hi:
                gap = sum(b["mean_p"] - b["freq"] for b in hi) / len(hi)
                cal["verdict"] = ("Overconfident when you feel sure: your 70%+ calls come true less often than you say."
                                  if gap > 0.1 else
                                  "Underconfident: your confident calls come true more often than you claim."
                                  if gap < -0.1 else "Well calibrated at the confident end.")
            d30, d60 = iso(now - timedelta(days=30)), iso(now - timedelta(days=60))

            def tag_counts(start, end, kind="tag"):
                return Counter({r["tag"]: r["n"] for r in self._q(
                    "SELECT t.tag, count(*) n FROM tags t JOIN entries e ON e.id=t.entry_id "
                    "WHERE t.kind=? AND e.created_at >= ? AND e.created_at < ? AND t.tag NOT IN ('keep','star') GROUP BY t.tag",
                    (kind, start, end))})
            now_c, before_c = tag_counts(d30, iso(now + timedelta(days=1))), tag_counts(d60, d30)
            themes = [{"tag": t, "now": now_c[t], "before": before_c.get(t, 0), "delta": now_c[t] - before_c.get(t, 0)}
                      for t in set(now_c) | set(before_c)]
            themes.sort(key=lambda x: (-(x["now"] + x["before"]), x["tag"]))
            themes = themes[:10]
            people = [{"person": r["tag"], "n": r["n"], "last": ago(to_dt(r["last"]), now)} for r in self._q(
                "SELECT t.tag, count(*) n, max(e.created_at) last FROM tags t JOIN entries e ON e.id=t.entry_id "
                "WHERE t.kind='person' AND e.created_at >= ? GROUP BY t.tag ORDER BY n DESC LIMIT 8",
                (iso(now - timedelta(days=90)),))]
            weeks = []
            monday = td - timedelta(days=td.weekday())
            for i in range(7, -1, -1):
                ws, we = monday - timedelta(weeks=i), monday - timedelta(weeks=i - 1)
                weeks.append({
                    "week": ws.isoformat(), "label": dfmt(ws, "%-d %b"),
                    "opened": self._one("SELECT count(*) n FROM loops WHERE created_at >= ? AND created_at < ?",
                                        (ws.isoformat(), we.isoformat()))["n"],
                    "closed": self._one("SELECT count(*) n FROM loops WHERE status='done' AND closed_at >= ? AND closed_at < ?",
                                        (ws.isoformat(), we.isoformat()))["n"],
                })
            closed30 = self._q("SELECT created_at, closed_at FROM loops WHERE status='done' AND closed_at >= ?", (d30,))
            ttc = sorted((to_dt(r["closed_at"]) - to_dt(r["created_at"])).days for r in closed30 if r["created_at"])
            opened30 = self._one("SELECT count(*) n FROM loops WHERE created_at >= ?", (d30,))["n"]
            kinds = {r["kind"]: r["n"] for r in self._q("SELECT kind, count(*) n FROM entries GROUP BY kind")}
            sources = {r["source"]: r["n"] for r in self._q(
                "SELECT source, count(*) n FROM entries WHERE created_at >= ? GROUP BY source", (iso(now - timedelta(days=90)),))}
            ev = Counter(r["type"] for r in self._q("SELECT type FROM events WHERE at >= ?", (d30,)))
            resurfaced_acted = ev["resurface_keep"] + ev["resurface_enough"] + ev["capsule_opened"] + ev["prediction_resolved"]
        return {
            "calibration": cal, "themes": themes, "people": people, "loop_weeks": weeks,
            "loops": {"opened_30": opened30, "closed_30": len(closed30),
                      "median_days_to_close": ttc[len(ttc) // 2] if ttc else None},
            "activity": self.activity(now=now), "kinds": kinds, "sources": sources,
            "engagement": {"returns_acted_30": resurfaced_acted, "questions_answered_30": ev["question_answered"],
                           "asks_30": ev["ask"], "captures_30": ev["capture"]},
            "stats": self.stats(now),
        }

    def export(self) -> dict:
        with self.lock:
            return {t: [dict(r) for r in self._q(f"SELECT * FROM {t}")]
                    for t in ("entries", "tags", "loops", "predictions", "capsules", "events", "shows", "episodes")}
