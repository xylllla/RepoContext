from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .index import RepoIndex
from .schema import CodeChunk
from .text import BM25, tokenize


@dataclass(frozen=True)
class RetrievalResult:
    chunk: CodeChunk
    score: float
    explanation: dict[str, Any]


class Retriever(Protocol):
    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]: ...


class RandomRetriever:
    def __init__(self, index: RepoIndex, seed: int = 42):
        self.index = index
        self.seed = seed

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        rng = random.Random(_derived_random_seed(self.seed, query))
        chunks = sorted(self.index.chunks, key=candidate_identity)
        rng.shuffle(chunks)
        return [RetrievalResult(c, 0.0, {"method": "random", "seed": self.seed}) for c in chunks[:top_k]]


class PathRetriever:
    PATH_WEIGHT = 1.0
    SYMBOL_WEIGHT = 2.0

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
            score = self.PATH_WEIGHT * path_overlap + self.SYMBOL_WEIGHT * symbol_overlap
            results.append(
                RetrievalResult(c, score, {"path_overlap": path_overlap, "symbol_overlap": symbol_overlap})
            )
        return _sort_results(results)[:top_k]


class BM25Retriever:
    def __init__(self, index: RepoIndex):
        self.index = index
        documents = [self._document(c) for c in index.chunks]
        self.bm25 = BM25(documents)

    @staticmethod
    def _document(c: CodeChunk) -> str:
        return f"{c.file_path}\n{c.chunk_type}\n{c.symbol}\n{c.text}"

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        results = []
        for i, c in enumerate(self.index.chunks):
            score = self.bm25.score(query, i)
            results.append(RetrievalResult(c, score, {"bm25": score}))
        return _sort_results(results)[:top_k]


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
    PATH_WEIGHT = 0.30
    SYMBOL_WEIGHT = 0.75
    CALL_WEIGHT = 0.35
    IMPORT_WEIGHT = 0.20
    COMPACT_BONUS = 0.25
    COMPACT_MAX_LINES = 60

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

            path_score = self.PATH_WEIGHT * len(q & path_tokens)
            symbol_score = self.SYMBOL_WEIGHT * len(q & symbol_tokens)
            dependency_score = self.CALL_WEIGHT * len(q & call_tokens) + self.IMPORT_WEIGHT * len(q & import_tokens)
            type_prior = self.TYPE_PRIOR.get(c.chunk_type, 1.0)
            line_count = max(1, c.end_line - c.start_line + 1)
            compact_bonus = self.COMPACT_BONUS if line_count <= self.COMPACT_MAX_LINES else 0.0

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
        return _sort_results(results)[:top_k]

    def score_decomposition(self, query: str, chunk: CodeChunk) -> dict[str, Any]:
        target_identity = candidate_identity(chunk)
        for i, candidate in enumerate(self.index.chunks):
            if candidate_identity(candidate) == target_identity:
                return self._score_decomposition(query, i, candidate)
        raise ValueError(f"Chunk is not part of this index: {target_identity}")

    def _score_decomposition(self, query: str, index: int, chunk: CodeChunk) -> dict[str, Any]:
        q = set(tokenize(query))
        bm25 = self.bm25.score(query, index)
        path_tokens = set(tokenize(chunk.file_path))
        symbol_tokens = set(tokenize(chunk.symbol))
        call_tokens = set(tokenize(" ".join(chunk.metadata.get("calls", []))))
        import_tokens = set(tokenize(" ".join(chunk.metadata.get("imports", []))))

        path_score = self.PATH_WEIGHT * len(q & path_tokens)
        symbol_score = self.SYMBOL_WEIGHT * len(q & symbol_tokens)
        call_score = self.CALL_WEIGHT * len(q & call_tokens)
        import_score = self.IMPORT_WEIGHT * len(q & import_tokens)
        dependency_score = call_score + import_score
        type_prior = self.TYPE_PRIOR.get(chunk.chunk_type, 1.0)
        line_count = max(1, chunk.end_line - chunk.start_line + 1)
        compact_bonus = self.COMPACT_BONUS if line_count <= self.COMPACT_MAX_LINES else 0.0
        pre_prior_score = bm25 + path_score + symbol_score + dependency_score + compact_bonus
        final_score = pre_prior_score * type_prior

        return {
            "bm25": bm25,
            "path": path_score,
            "symbol": symbol_score,
            "call": call_score,
            "import": import_score,
            "dependency": dependency_score,
            "compact_bonus": compact_bonus,
            "type_prior": type_prior,
            "pre_prior_score": pre_prior_score,
            "final_score": final_score,
        }


def make_retriever(
    method: str,
    index: RepoIndex,
    seed: int = 42,
    *,
    dense_backend: Any | None = None,
    dense_cache_dir: str | Path = "data/cache/embeddings",
    dense_batch_size: int = 32,
    dense_device: str | None = None,
    dense_model_id: str = "nomic-ai/CodeRankEmbed",
    candidate_fingerprint: str | None = None,
) -> Retriever:
    method = method.lower()
    if method == "random":
        return RandomRetriever(index, seed=seed)
    if method == "path":
        return PathRetriever(index)
    if method == "bm25":
        return BM25Retriever(index)
    if method in {"structure", "repocontext"}:
        return StructureAwareRetriever(index)
    if method in {"dense", "dense_coderank"}:
        from .dense import DenseRetriever

        return DenseRetriever(
            index,
            backend=dense_backend,
            candidate_fingerprint=candidate_fingerprint,
            cache_dir=dense_cache_dir,
            batch_size=dense_batch_size,
            model_id=dense_model_id,
            device=dense_device,
        )
    if method in {"hybrid", "hybrid_rrf"}:
        from .hybrid import HybridRetriever

        return HybridRetriever(
            index,
            dense_backend=dense_backend,
            candidate_fingerprint=candidate_fingerprint,
            dense_cache_dir=dense_cache_dir,
            dense_batch_size=dense_batch_size,
            dense_device=dense_device,
            dense_model_id=dense_model_id,
        )
    raise ValueError(f"Unknown retrieval method: {method}")


def candidate_identity(chunk: CodeChunk) -> tuple[str, str, str, int, int]:
    return (chunk.file_path, chunk.symbol, chunk.chunk_type, chunk.start_line, chunk.end_line)


def _derived_random_seed(seed: int, query: str) -> int:
    digest = hashlib.sha256(f"{seed}\n{query}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def _sort_results(results: list[RetrievalResult]) -> list[RetrievalResult]:
    return sorted(results, key=lambda result: (-result.score, candidate_identity(result.chunk)))
