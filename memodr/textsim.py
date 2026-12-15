"""Tiny TF-IDF index: enough for 'related across time' and keyword recall.

Swap for embeddings later (see DESIGN.md roadmap); the interface stays the same:
index.similar(doc_id) and index.search(query).
"""
from __future__ import annotations

import math
import re
from collections import Counter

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


class Index:
    def __init__(self, docs: dict[int, str]):
        self.tf = {i: Counter(tokens(t)) for i, t in docs.items()}
        df: Counter = Counter()
        for c in self.tf.values():
            df.update(c.keys())
        n = max(len(docs), 1)
        self.idf = {w: math.log((n + 1) / (d + 1)) + 1 for w, d in df.items()}
        self.vec = {i: self._weigh(c) for i, c in self.tf.items()}

    def _weigh(self, counts: Counter) -> dict[str, float]:
        v = {w: (1 + math.log(c)) * self.idf.get(w, 1.0) for w, c in counts.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {w: x / norm for w, x in v.items()}

    @staticmethod
    def _cos(a: dict[str, float], b: dict[str, float]) -> float:
        if len(a) > len(b):
            a, b = b, a
        return sum(x * b.get(w, 0.0) for w, x in a.items())

    def similar_to_text(self, text: str, exclude: set[int] | None = None, k: int = 5) -> list[tuple[int, float]]:
        q = self._weigh(Counter(tokens(text)))
        exclude = exclude or set()
        scored = [(i, self._cos(q, v)) for i, v in self.vec.items() if i not in exclude]
        return sorted((s for s in scored if s[1] > 0), key=lambda s: -s[1])[:k]

    def similar(self, doc_id: int, k: int = 5) -> list[tuple[int, float]]:
        q = self.vec.get(doc_id)
        if not q:
            return []
        scored = [(i, self._cos(q, v)) for i, v in self.vec.items() if i != doc_id]
        return sorted((s for s in scored if s[1] > 0), key=lambda s: -s[1])[:k]

    def search(self, query: str, k: int = 20) -> list[tuple[int, float]]:
        return self.similar_to_text(query, k=k)
