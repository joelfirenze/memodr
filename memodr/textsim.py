"""Tiny TF-IDF index: enough for 'related across time' and keyword recall.

Swap for embeddings later (see DESIGN.md roadmap); the interface stays the same:
index.similar(doc_id) and index.search(query).
"""
from __future__ import annotations

import math
import re
from array import array
from collections import Counter, defaultdict

STOP = set("""
a about above after again against all am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have
having he her here hers herself him himself his how i if in into is it its itself just like me more
most my myself no nor not now of off on once only or other our ours ourselves out over own same she
should so some such than that the their theirs them themselves then there these they this those
through to too under until up very was we were what when where which while who whom why will with
would you your yours yourself yourselves im ive dont didnt cant wont really maybe still also got get
going go one thing things think today yesterday tomorrow week day time bit lot much need want back
know make made way feel felt keep todo predict future decided remind remember
""".split())

TOKEN_RE = re.compile(r"[a-z][a-z0-9'-]{1,}")


def tokens(text: str) -> list[str]:
    out = []
    for raw in TOKEN_RE.findall(text.lower()):
        w = raw.strip("'-")
        if len(w) < 3 or w in STOP:
            continue
        # crude stemming: plural/verb endings
        for suf in ("ing", "ed", "es", "s"):
            if len(w) > 5 and w.endswith(suf):
                w = w[: -len(suf)]
                break
        out.append(w)
    return out


INDEX_CHARS = 40_000  # what an entry is about shows in its first pages; reading on is most of the indexing time
TERMS = 150  # each entry keeps its strongest words: plenty to find and match it, a fraction of the memory


class Index:
    """Each entry as its strongest words, weighted by TF-IDF, plus a list of the entries each word is
    strong in, so a search only looks at entries that share a word with it. New entries can be added
    without rebuilding; the word weights drift a little until the next full build.

    docs: {id: text}, or a function that returns (id, text) pairs afresh each time it's called: the index
    reads them twice (once to count words, once to weigh them) instead of holding every entry's words."""

    def __init__(self, docs):
        pairs = (lambda: docs.items()) if isinstance(docs, dict) else docs
        self.df: Counter = Counter()
        self.n = 0
        for _, t in pairs():
            self.df.update(set(tokens(t[:INDEX_CHARS])))
            self.n += 1
        self.built_n = self.n
        self.idf = {w: self._idf(d) for w, d in self.df.items()}
        self.vec: dict[int, tuple[tuple[str, ...], array]] = {}
        self.post: dict[str, tuple[array, array]] = {}
        for i, t in pairs():
            self._put(i, Counter(tokens(t[:INDEX_CHARS])))

    def _idf(self, d: int) -> float:
        return math.log((max(self.n, 1) + 1) / (d + 1)) + 1

    def _weigh(self, counts: Counter, cap: int | None = None) -> dict[str, float]:
        new = self._idf(0)
        v = {w: (1 + math.log(c)) * self.idf.get(w, new) for w, c in counts.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        top = sorted(v.items(), key=lambda kv: -kv[1])[:cap] if cap and len(v) > cap else v.items()
        return {w: x / norm for w, x in top}

    def _put(self, i: int, counts: Counter) -> None:
        v = self._weigh(counts, TERMS)
        self.vec[i] = (tuple(v), array("f", v.values()))
        for w, x in v.items():
            ids, ws = self.post.get(w) or self.post.setdefault(w, (array("i"), array("f")))
            ids.append(i)
            ws.append(x)

    def add(self, docs: dict[int, str]) -> None:
        """Entries written since the index was built."""
        for i, t in docs.items():
            c = Counter(tokens(t[:INDEX_CHARS]))
            self.df.update(c.keys())
            self.n += 1
            for w in c:
                if w not in self.idf:
                    self.idf[w] = self._idf(self.df[w])
            self._put(i, c)

    def remove(self, ids) -> None:
        """Entries deleted, or rewritten (add them again after). Lists are replaced, not shortened, so a search
        going on in another thread still sees a whole one."""
        gone = {i for i in ids if i in self.vec}
        for w in {w for i in gone for w in self.vec[i][0]}:
            old_ids, old_ws = self.post[w]
            keep = [n for n, i in enumerate(old_ids) if i not in gone]
            self.df[w] = max(1, self.df[w] - (len(old_ids) - len(keep)))
            self.post[w] = (array("i", [old_ids[n] for n in keep]), array("f", [old_ws[n] for n in keep]))
        for i in gone:
            del self.vec[i]
        self.n -= len(gone)

    @classmethod
    def restore(cls, words: list[str], counts, ids, sizes, terms, weights, n: int, built_n: int) -> "Index":
        """An index put back together from what cache.save_index wrote."""
        self = cls({})
        self.df, self.n, self.built_n = Counter(dict(zip(words, counts))), n, built_n
        self.idf = {w: self._idf(d) for w, d in self.df.items()}
        post, at = {}, 0
        for i, size in zip(ids, sizes):
            ts, ws = terms[at:at + size], weights[at:at + size]
            at += size
            self.vec[i] = (tuple([words[t] for t in ts]), ws)
            for t, x in zip(ts, ws):
                if t in post:
                    a, b = post[t]
                else:
                    a, b = post[t] = (array("i"), array("f"))
                a.append(i)
                b.append(x)
        self.post = {words[t]: p for t, p in post.items()}
        return self

    def stale(self) -> bool:
        """Grown enough since the full build that the word weights are worth working out again."""
        return self.n > self.built_n * 1.2 + 50

    def _top(self, q: dict[str, float], exclude: set[int], k: int) -> list[tuple[int, float]]:
        acc: dict[int, float] = defaultdict(float)
        for w, x in q.items():
            if w in self.post:
                ids, ws = self.post[w]
                for i, y in zip(ids, ws):
                    acc[i] += x * y
        for i in exclude:
            acc.pop(i, None)
        return sorted((s for s in acc.items() if s[1] > 0), key=lambda s: -s[1])[:k]

    def similar_to_text(self, text: str, exclude: set[int] | None = None, k: int = 5) -> list[tuple[int, float]]:
        return self._top(self._weigh(Counter(tokens(text[:INDEX_CHARS]))), exclude or set(), k)

    def similar(self, doc_id: int, k: int = 5) -> list[tuple[int, float]]:
        v = self.vec.get(doc_id)
        return self._top(dict(zip(*v)), {doc_id}, k) if v else []

    def search(self, query: str, k: int = 20) -> list[tuple[int, float]]:
        return self.similar_to_text(query, k=k)
