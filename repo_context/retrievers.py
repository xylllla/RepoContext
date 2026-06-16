from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Protocol

from .index import RepoIndex
from .schema import CodeChunk
from .text import BM25, tokenize


@dataclass(frozen=True)
class RetrievalResult:
    chunk: CodeChunk
    score: float
    explanation: dict[str, float | str]


class Retriever(Protocol):
    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]: ...


class RandomRetriever:
    def __init__(self, index: RepoIndex, seed: int = 42):
        self.index = index
        self.seed = seed

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        rng = random.Random(self.seed + hash(query) % 10000)
        chunks = self.index.chunks[:]
        rng.shuffle(chunks)
        return [RetrievalResult(c, 0.0, {"method": "random"}) for c in chunks[:top_k]]


class PathRetriever:
    def __init__(self, index: RepoIndex):
        self.index = index

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        q = set(tokenize(query))
        results: list[RetrievalResult] = []
        for c in self.index.chunks:
            path_tokens = set(tokenize(c.file_path))
            symbol_tokens = set(tokenize(c.symbol))
            path_overlap = len(q & path_tokens)
            symbol_overlap = len(q & symbol_tokens)
            score = path_overlap + 2.0 * symbol_overlap
            results.append(
                RetrievalResult(c, score, {"path_overlap": path_overlap, "symbol_overlap": symbol_overlap})
            )
        return sorted(results, key=lambda r: r.score, reverse=True)[:top_k]


class BM25Retriever:
    def __init__(self, index: RepoIndex):
        self.index = index
        documents = [self._document(c) for c in index.chunks]
        self.bm25 = BM25(documents)

    @staticmethod
    def _document(c: CodeChunk) -> str:
        meta = " ".join(c.metadata.get("imports", [])) + " " + " ".join(c.metadata.get("calls", []))
        return f"{c.file_path}\n{c.chunk_type}\n{c.symbol}\n{meta}\n{c.text}"

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        results = []
        for i, c in enumerate(self.index.chunks):
            score = self.bm25.score(query, i)
            results.append(RetrievalResult(c, score, {"bm25": score}))
        return sorted(results, key=lambda r: r.score, reverse=True)[:top_k]


class StructureAwareRetriever:
    """RepoContext MVP retriever.

    This is intentionally simple and explainable for an MVP. It can be improved later with
    embeddings, Tree-sitter, call graph expansion, and learned reranking.
    """

    TYPE_PRIOR = {
        "method": 1.15,
        "function": 1.12,
        "class": 1.08,
        "import_block": 0.95,
        "file": 0.90,
    }

    def __init__(self, index: RepoIndex):
        self.index = index
        documents = [self._document(c) for c in index.chunks]
        self.bm25 = BM25(documents)

    @staticmethod
    def _document(c: CodeChunk) -> str:
        calls = " ".join(c.metadata.get("calls", []))
        imports = " ".join(c.metadata.get("imports", []))
        methods = " ".join(c.metadata.get("methods", []))
        return f"{c.file_path}\n{c.chunk_type}\n{c.symbol}\n{calls}\n{imports}\n{methods}\n{c.text}"

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        q = set(tokenize(query))
        results: list[RetrievalResult] = []
        for i, c in enumerate(self.index.chunks):
            bm25 = self.bm25.score(query, i)
            path_tokens = set(tokenize(c.file_path))
            symbol_tokens = set(tokenize(c.symbol))
            call_tokens = set(tokenize(" ".join(c.metadata.get("calls", []))))
            import_tokens = set(tokenize(" ".join(c.metadata.get("imports", []))))

            path_score = 0.30 * len(q & path_tokens)
            symbol_score = 0.75 * len(q & symbol_tokens)
            dependency_score = 0.35 * len(q & call_tokens) + 0.20 * len(q & import_tokens)
            type_prior = self.TYPE_PRIOR.get(c.chunk_type, 1.0)
            line_count = max(1, c.end_line - c.start_line + 1)
            compact_bonus = 0.25 if line_count <= 60 else 0.0

            score = (bm25 + path_score + symbol_score + dependency_score + compact_bonus) * type_prior
            results.append(
                RetrievalResult(
                    c,
                    score,
                    {
                        "bm25": round(bm25, 4),
                        "path": round(path_score, 4),
                        "symbol": round(symbol_score, 4),
                        "dependency": round(dependency_score, 4),
                        "type_prior": type_prior,
                        "compact_bonus": compact_bonus,
                    },
                )
            )
        return sorted(results, key=lambda r: r.score, reverse=True)[:top_k]


def make_retriever(method: str, index: RepoIndex) -> Retriever:
    method = method.lower()
    if method == "random":
        return RandomRetriever(index)
    if method == "path":
        return PathRetriever(index)
    if method == "bm25":
        return BM25Retriever(index)
    if method in {"structure", "repocontext"}:
        return StructureAwareRetriever(index)
    raise ValueError(f"Unknown retrieval method: {method}")
