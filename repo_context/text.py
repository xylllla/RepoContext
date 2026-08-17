from __future__ import annotations

import math
import re
from collections import Counter

TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z_0-9]*|\d+")
IDENTIFIER_PART_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|[0-9]|$)|[A-Z]?[a-z]+|[0-9]+")
BM25_DEFAULT_K1 = 1.5
BM25_DEFAULT_B = 0.75


def split_identifier(token: str) -> list[str]:
    parts: list[str] = []
    for piece in token.replace("-", "_").split("_"):
        parts.extend(match.group(0) for match in IDENTIFIER_PART_RE.finditer(piece))
    return [p.lower() for p in parts if p]


def tokenize(text: str) -> list[str]:
    raw = TOKEN_RE.findall(text)
    tokens: list[str] = []
    for tok in raw:
        raw_lower = tok.lower()
        tokens.append(raw_lower)
        tokens.extend(part for part in split_identifier(tok) if part != raw_lower)
    return [t for t in tokens if len(t) > 1]


class BM25:
    """Tiny BM25 implementation to avoid heavyweight dependencies."""

    def __init__(self, documents: list[str], k1: float = BM25_DEFAULT_K1, b: float = BM25_DEFAULT_B):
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
