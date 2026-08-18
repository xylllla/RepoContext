from __future__ import annotations

from pathlib import Path
from typing import Any

from .dense import (
    DENSE_DEFAULT_BATCH_SIZE,
    DENSE_DEFAULT_CACHE_DIR,
    DENSE_DOCUMENT_REPRESENTATION_VERSION,
    DENSE_MODEL_ID,
    DenseRetriever,
    EmbeddingBackend,
    dense_method_config,
)
from .index import RepoIndex
from .retrievers import BM25Retriever, RetrievalResult, candidate_identity

HYBRID_METHOD_ID = "hybrid_rrf"
HYBRID_DISPLAY_NAME = "Hybrid (BM25 + CodeRankEmbed RRF)"
HYBRID_METHOD_FAMILY = "hybrid-lexical-semantic"
RRF_K = 60
RRF_SOURCE_DEPTH = 100


class HybridRetriever:
    def __init__(
        self,
        index: RepoIndex,
        dense_backend: EmbeddingBackend | None = None,
        *,
        candidate_fingerprint: str | None = None,
        dense_cache_dir: str | Path = DENSE_DEFAULT_CACHE_DIR,
        dense_batch_size: int = DENSE_DEFAULT_BATCH_SIZE,
        dense_device: str | None = None,
        dense_model_id: str = DENSE_MODEL_ID,
        rrf_k: int = RRF_K,
        source_depth: int = RRF_SOURCE_DEPTH,
    ):
        self.index = index
        self.rrf_k = rrf_k
        self.source_depth = source_depth
        self.bm25 = BM25Retriever(index)
        self.dense = DenseRetriever(
            index,
            backend=dense_backend,
            candidate_fingerprint=candidate_fingerprint,
            cache_dir=dense_cache_dir,
            batch_size=dense_batch_size,
            model_id=dense_model_id,
            device=dense_device,
            allow_cache_miss=False,
        )
        self.last_diagnostics: dict[str, Any] = {}

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        bm25_results = self.bm25.retrieve(query, top_k=self.source_depth)
        dense_results = self.dense.retrieve(query, top_k=self.source_depth)
        fused = reciprocal_rank_fusion(
            {"bm25": bm25_results, "dense": dense_results},
            rrf_k=self.rrf_k,
            source_depth=self.source_depth,
        )
        self.last_diagnostics = {
            "rrf_k": self.rrf_k,
            "source_depth": self.source_depth,
            "bm25_source_count": len(bm25_results),
            "dense_source_count": len(dense_results),
            "dense_diagnostics": self.dense.last_diagnostics,
        }
        return fused[:top_k]

    def method_config(self, bm25_config: dict[str, Any] | None = None) -> dict[str, Any]:
        return hybrid_method_config(
            dense_config=self.dense.method_config(),
            bm25_config=bm25_config,
            rrf_k=self.rrf_k,
            source_depth=self.source_depth,
        )


def reciprocal_rank_fusion(
    source_rankings: dict[str, list[RetrievalResult]],
    *,
    rrf_k: int = RRF_K,
    source_depth: int = RRF_SOURCE_DEPTH,
) -> list[RetrievalResult]:
    source_names = list(source_rankings)
    chunks: dict[tuple[str, str, str, int, int], Any] = {}
    scores: dict[tuple[str, str, str, int, int], float] = {}
    evidence: dict[tuple[str, str, str, int, int], dict[str, Any]] = {}

    for source_name, results in source_rankings.items():
        for rank, result in enumerate(results[:source_depth], start=1):
            identity = candidate_identity(result.chunk)
            contribution = 1.0 / (rrf_k + rank)
            chunks.setdefault(identity, result.chunk)
            scores[identity] = scores.get(identity, 0.0) + contribution
            evidence.setdefault(identity, {})[f"{source_name}_rank"] = rank
            evidence[identity][f"{source_name}_rrf"] = contribution

    fused: list[RetrievalResult] = []
    for identity, chunk in chunks.items():
        explanation: dict[str, Any] = {}
        for source_name in source_names:
            source_evidence = evidence.get(identity, {})
            explanation[f"{source_name}_rank"] = source_evidence.get(f"{source_name}_rank")
            explanation[f"{source_name}_rrf"] = source_evidence.get(f"{source_name}_rrf", 0.0)
        explanation["rrf_score"] = scores[identity]
        explanation["rrf_k"] = rrf_k
        explanation["source_depth"] = source_depth
        fused.append(RetrievalResult(chunk=chunk, score=scores[identity], explanation=explanation))

    return sorted(fused, key=lambda result: (-result.score, candidate_identity(result.chunk)))


def is_hybrid_method(method: str) -> bool:
    return method.lower() in {"hybrid", HYBRID_METHOD_ID}


def hybrid_method_config(
    *,
    dense_config: dict[str, Any] | None = None,
    bm25_config: dict[str, Any] | None = None,
    rrf_k: int = RRF_K,
    source_depth: int = RRF_SOURCE_DEPTH,
) -> dict[str, Any]:
    dense = dense_config or dense_method_config()
    return {
        "method_id": HYBRID_METHOD_ID,
        "display_name": HYBRID_DISPLAY_NAME,
        "family": HYBRID_METHOD_FAMILY,
        "components": ["bm25", "dense_coderank"],
        "rrf_k": rrf_k,
        "source_depth": source_depth,
        "fusion": "sum(1 / (rrf_k + source_rank))",
        "rank_indexing": "1-based",
        "bm25_config": bm25_config or {"method_id": "bm25", "frozen_baseline": "Classical Baselines v1"},
        "dense_model_id": dense.get("model_id", DENSE_MODEL_ID),
        "dense_model_revision": dense.get("model_revision"),
        "dense_document_representation_version": dense.get(
            "document_representation_version", DENSE_DOCUMENT_REPRESENTATION_VERSION
        ),
        "dense_config": dense,
        "tie_break": "RRF score descending, then candidate identity ascending",
    }
