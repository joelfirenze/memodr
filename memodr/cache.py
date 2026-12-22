"""What Memodr has already worked out, kept so it isn't worked out again.

Memo: answers in memory, each kept until something it was made from changes.
save_index / load_index: the search index on disk, so a restart picks it up instead of reading the whole brain.
Everything here can be deleted at any time: Memodr makes it again from the brain file.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import sys
import threading
import zlib
from array import array
from collections import Counter, OrderedDict
from pathlib import Path

from . import textsim, topics

WORTH_SAVING = 500  # entries: below this, building the index is quicker than anyone can notice


class Memo:
    """Answers by name, each with the version of the brain it was made from. The least used go first."""

    def __init__(self, size: int = 256):
        self.size, self._kept, self._lock = size, OrderedDict(), threading.Lock()

    def get(self, key, version, make):
        """The kept answer if nothing it depends on has changed, else a new one. Treat what you get as read-only.
        `version` is read before `make` runs, so a change made meanwhile means it's worked out again next time."""
        with self._lock:
            hit = self._kept.get(key)
            if hit and hit[0] == version:
                self._kept.move_to_end(key)
                return hit[1]
        value = make()
        self.put(key, version, value)
        return value

    def peek(self, key):
        """(version, answer) as last kept, however old, or None."""
        with self._lock:
            return self._kept.get(key)

    def put(self, key, version, value) -> None:
        with self._lock:
            self._kept[key] = (version, value)
            self._kept.move_to_end(key)
            while len(self._kept) > self.size:
                self._kept.popitem(last=False)


# ── the search index on disk ───────────────────────────────────────────────
def index_path(brain) -> Path:
    # iCloud leaves names ending in .nosync alone: no point syncing something any computer can make again
    return Path(brain.path).resolve().parent / "cache.nosync" / f"{Path(brain.path).stem}.index"


def _made_by(brain) -> str:
    """Changes when the code that decides what goes in the index does, so an old file is never misread."""
    parts = [Path(textsim.__file__).read_bytes(), Path(__file__).read_bytes(),
             inspect.getsource(type(brain)._index_text).encode(), inspect.getsource(topics._words).encode(),
             repr((sys.byteorder, array("i").itemsize, sorted(topics.GENERIC))).encode()]
    return hashlib.sha256(b"\0".join(parts)).hexdigest()


def _fingerprint(brain, upto: int) -> str:
    """The last few entries the index knows: a brain put back from a backup, then written in, won't match."""
    rows = brain._q("SELECT id, created_at, substr(text,1,200) FROM entries WHERE id <= ? ORDER BY id DESC LIMIT 20", (upto,))
    return hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()


def save_index(brain, index, key: tuple, topic_df: tuple | None) -> None:
    words = list(index.df)
    number = {w: i for i, w in enumerate(words)}
    terms, weights, sizes = array("i"), array("f"), array("i")
    for ws, xs in index.vec.values():
        terms.extend([number[w] for w in ws])
        weights.extend(xs)
        sizes.append(len(ws))
    _, tdf, tn = topic_df or (None, {}, 0)
    parts = [" ".join(words).encode(), array("i", index.df.values()).tobytes(), array("i", index.vec).tobytes(),
             sizes.tobytes(), terms.tobytes(), weights.tobytes(),
             "\n".join(tdf).encode(), array("i", tdf.values()).tobytes()]
    crc = 0
    for p in parts:
        crc = zlib.crc32(p, crc)
    head = {"made_by": _made_by(brain), "key": key, "entries": _fingerprint(brain, key[0]), "n": index.n,
            "built_n": index.built_n, "topic": [topic_df[0], tn] if topic_df else None,
            "sizes": [len(p) for p in parts], "crc": crc}
    path = index_path(brain)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    try:
        with open(part, "wb") as f:
            f.write(json.dumps(head).encode() + b"\n")
            for p in parts:
                f.write(p)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def load_index(brain) -> tuple | None:
    """(index, its key, word counts), or None if there's no saved one that fits this brain and this code."""
    try:
        with open(index_path(brain), "rb") as f:
            head = json.loads(f.readline())
            key = tuple(head["key"])
            if head["made_by"] != _made_by(brain) or head["entries"] != _fingerprint(brain, key[0]):
                return None
            parts = [f.read(n) for n in head["sizes"]]
        crc = 0
        for p in parts:
            crc = zlib.crc32(p, crc)
        if crc != head["crc"]:
            return None
        words = parts[0].decode().split(" ") if parts[0] else []
        counts, ids, sizes, terms = (array("i", p) for p in parts[1:5])
        index = textsim.Index.restore(words, counts, ids, sizes, terms, array("f", parts[5]), head["n"], head["built_n"])
        topic = None
        if head["topic"]:
            topic = (head["topic"][0], Counter(dict(zip(parts[6].decode().split("\n"), array("i", parts[7])))), head["topic"][1])
        return index, key, topic
    except (OSError, ValueError, KeyError, IndexError, TypeError):  # none yet, or damaged: it gets built again
        return None
