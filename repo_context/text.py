from __future__ import annotations

import math
import re
from collections import Counter

TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z_0-9]*|\d+")
CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def split_identifier(token: str) -> list[str]:
    parts: list[str] = []
    for piece in token.replace("-", "_").split("_"):
        parts.extend(CAMEL_RE.sub(" ", piece).split())
    return [p.lower() for p in parts if p]


def tokenize(text: str) -> list[str]:
    raw = TOKEN_RE.findall(text)
    tokens: list[str] = []
    for tok in raw:
        tokens.append(tok.lower())
        tokens.extend(split_identifier(tok))
    return [t for t in tokens if len(t) > 1]


class BM25:
    """Tiny BM25 implementation to avoid heavyweight dependencies."""

    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.docs = [tokenize(doc) for doc in documents]
        self.doc_lens = [len(doc) for doc in self.docs]
        self.avgdl = sum(self.doc_lens) / max(1, len(self.doc_lens))
        self.tfs = [Counter(doc) for doc in self.docs]
        df: Counter[str] = Counter()
        for doc in self.docs:
            df.update(set(doc))
        self.idf = {
            term: math.log(1 + (len(self.docs) - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def score(self, query: str, idx: int) -> float:
        q_tokens = tokenize(query)
        tf = self.tfs[idx]
        dl = self.doc_lens[idx] or 1
        score = 0.0
        for term in q_tokens:
            if term not in tf:
                continue
            idf = self.idf.get(term, 0.0)
            freq = tf[term]
            denom = freq + self.k1 * (1 - self.b + self.b * dl / max(self.avgdl, 1e-9))
            score += idf * freq * (self.k1 + 1) / denom
        return score
