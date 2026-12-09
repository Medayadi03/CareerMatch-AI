"""Okapi BM25 over the CV passages (lexical half of the hybrid search). 0 dependency.

score(q, d) = sum over query terms t of idf(t) * f(t,d) * (k1 + 1)
              / (f(t,d) + k1 * (1 - b + b * |d| / avgdl))
idf(t) = ln(1 + (N - n(t) + 0.5) / (n(t) + 0.5)), k1 = 1.5, b = 0.75 (usual defaults).
"""

import math
import re
from collections import Counter

from app.extraction.grounding import norm

TOKEN = re.compile(r"[a-z0-9+#]+(?:[./-][a-z0-9+#]+)*")
STOPWORDS = frozenset(
    "a au aux avec ce ces dans de des du en et la le les leur l d un une pour par sur "
    "the of and to in for with on an or at by from as is are be using use avec".split()
)


def tokens(text: str) -> list[str]:
    return [t for t in TOKEN.findall(norm(text)) if t not in STOPWORDS]


class Bm25:
    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs = [Counter(tokens(d)) for d in documents]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avgdl = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0.0
        frequency: Counter[str] = Counter()
        for doc in self.docs:
            frequency.update(doc.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in frequency.items()}

    def scores(self, query: str) -> list[float]:
        terms = tokens(query)
        result = []
        for doc, length in zip(self.docs, self.lengths, strict=True):
            score = 0.0
            for term in terms:
                f = doc.get(term, 0)
                if f:
                    denominator = f + self.k1 * (1 - self.b + self.b * length / (self.avgdl or 1))
                    score += self.idf[term] * f * (self.k1 + 1) / denominator
            result.append(score)
        return result
