from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from repo_context.dense import DENSE_QUERY_PREFIX, DenseRetriever
from repo_context.evaluation.evaluator import evaluate_methods
from repo_context.evaluation.metrics import candidate_fingerprint
from repo_context.hybrid import RRF_K, RRF_SOURCE_DEPTH, HybridRetriever, hybrid_method_config, reciprocal_rank_fusion
from repo_context.index import RepoIndex
from repo_context.retrievers import RetrievalResult
from repo_context.schema import CodeChunk


def test_rrf_exact_math_uses_bm25_and_dense_ranks():
    a = _chunk("src/a.py", "A")
    b = _chunk("src/b.py", "B")

    fused = reciprocal_rank_fusion(
        {
            "bm25": [_result(a, 100.0), _result(b, 1.0)],
            "dense": [_result(b, 0.9), _result(a, 0.1)],
        }
    )

    expected = 1 / (RRF_K + 1) + 1 / (RRF_K + 2)
    assert fused[0].chunk.symbol == "A"
    assert fused[0].score == pytest.approx(expected)
    assert fused[1].score == pytest.approx(expected)
    assert fused[0].explanation["bm25_rank"] == 1
    assert fused[0].explanation["dense_rank"] == 2


def test_rrf_candidate_from_one_source_has_zero_other_contribution():
    a = _chunk("src/a.py", "A")
    fused = reciprocal_rank_fusion({"bm25": [_result(a, 10.0)], "dense": []})

    assert fused[0].score == pytest.approx(1 / (RRF_K + 1))
    assert fused[0].explanation["bm25_rank"] == 1
    assert fused[0].explanation["dense_rank"] is None
    assert fused[0].explanation["dense_rrf"] == 0.0


def test_rrf_rank_is_one_based():
    a = _chunk("src/a.py", "A")

    fused = reciprocal_rank_fusion({"bm25": [_result(a, 99.0)]})

    assert fused[0].score == pytest.approx(1 / 61)
    assert fused[0].score != pytest.approx(1 / 60)


def test_rrf_source_depth_limits_contributing_candidates():
    chunks = [_chunk(f"src/{i:03d}.py", f"C{i:03d}") for i in range(101)]
    fused = reciprocal_rank_fusion({"bm25": [_result(chunk, 1.0) for chunk in chunks]}, source_depth=100)

    assert len(fused) == 100
    assert all(result.chunk.symbol != "C100" for result in fused)


def test_rrf_uses_stable_candidate_identity_tie_break():
    a = _chunk("src/a.py", "A")
    z = _chunk("src/z.py", "Z")

    fused = reciprocal_rank_fusion({"bm25": [_result(z, 1.0), _result(a, 1.0)], "dense": [_result(a, 1.0), _result(z, 1.0)]})

    assert [result.chunk.file_path for result in fused] == ["src/a.py", "src/z.py"]


def test_hybrid_sources_share_same_candidate_universe(tmp_path: Path):
    chunks = [_chunk("src/a.py", "A", text="alpha"), _chunk("src/b.py", "B", text="beta")]
    index = RepoIndex(Path("."), chunks)
    backend = _backend_for(chunks, query="alpha")
    _prime_dense_cache(index, backend, tmp_path)
    fingerprint = candidate_fingerprint(index.chunks)

    hybrid = HybridRetriever(index, dense_backend=backend, dense_cache_dir=tmp_path, candidate_fingerprint=fingerprint)

    assert hybrid.bm25.index is index
    assert hybrid.dense.index is index
    assert {chunk.compact_header() for chunk in hybrid.dense.ordered_chunks} == {
        chunk.compact_header() for chunk in index.chunks
    }


def test_hybrid_reuses_valid_dense_cache_without_candidate_reencoding(tmp_path: Path):
    chunks = [_chunk("src/a.py", "A", text="alpha"), _chunk("src/b.py", "B", text="beta")]
    index = RepoIndex(Path("."), chunks)
    backend = _backend_for(chunks, query="alpha")
    _prime_dense_cache(index, backend, tmp_path)
    backend.encode_document_calls = 0
    fingerprint = candidate_fingerprint(index.chunks)

    results = HybridRetriever(
        index,
        dense_backend=backend,
        dense_cache_dir=tmp_path,
        candidate_fingerprint=fingerprint,
    ).retrieve("alpha", top_k=2)

    assert results
    assert backend.encode_document_calls == 0
    assert backend.query_inputs == [[DENSE_QUERY_PREFIX + "alpha"]]


def test_dense_raw_cosine_magnitude_does_not_affect_rrf_when_rank_is_unchanged():
    a = _chunk("src/a.py", "A")
    b = _chunk("src/b.py", "B")

    low = reciprocal_rank_fusion({"dense": [_result(a, 0.2), _result(b, 0.1)]})
    high = reciprocal_rank_fusion({"dense": [_result(a, 200.0), _result(b, 100.0)]})

    assert [(r.chunk.symbol, r.score) for r in low] == [(r.chunk.symbol, r.score) for r in high]


def test_bm25_raw_score_magnitude_does_not_affect_rrf_when_rank_is_unchanged():
    a = _chunk("src/a.py", "A")
    b = _chunk("src/b.py", "B")

    low = reciprocal_rank_fusion({"bm25": [_result(a, 2.0), _result(b, 1.0)]})
    high = reciprocal_rank_fusion({"bm25": [_result(a, 2000.0), _result(b, 1000.0)]})

    assert [(r.chunk.symbol, r.score) for r in low] == [(r.chunk.symbol, r.score) for r in high]


def test_hybrid_method_config_records_frozen_rrf_components():
    config = hybrid_method_config(
        dense_config={
            "method_id": "dense_coderank",
            "model_id": "nomic-ai/CodeRankEmbed",
            "model_revision": "rev",
            "document_representation_version": "dense-code-v1",
        },
        bm25_config={"method_id": "bm25"},
    )

    assert config["method_id"] == "hybrid_rrf"
    assert config["components"] == ["bm25", "dense_coderank"]
    assert config["rrf_k"] == 60
    assert config["source_depth"] == 100
    assert config["rank_indexing"] == "1-based"
    assert config["dense_model_revision"] == "rev"
    assert config["bm25_config"]["method_id"] == "bm25"


def test_hybrid_evaluator_uses_canonical_method_metadata_with_fake_backend():
    backend = FakeEmbeddingBackend({})
    results = evaluate_methods([], ["hybrid", "hybrid_rrf"], cache_dir=Path("."), dense_backend=backend)

    for requested in ("hybrid", "hybrid_rrf"):
        assert results[requested]["requested_method"] == requested
        assert results[requested]["method"] == "hybrid_rrf"
        assert results[requested]["method_id"] == "hybrid_rrf"
        assert results[requested]["display_name"] == "Hybrid (BM25 + CodeRankEmbed RRF)"
        assert results[requested]["method_config"]["rrf_k"] == 60
        assert results[requested]["method_config"]["source_depth"] == 100


class FakeEmbeddingBackend:
    model_id = "fake-code-embed"
    model_revision = "fake-revision"
    max_seq_length = 8192
    device = "cpu"
    embedding_dimension = 2

    def __init__(self, vectors: dict[str, list[float]]):
        self.vectors = vectors
        self.encode_document_calls = 0
        self.document_inputs: list[list[str]] = []
        self.query_inputs: list[list[str]] = []

    def encode_documents(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.encode_document_calls += 1
        self.document_inputs.append(list(texts))
        return np.asarray([self.vectors.get(text, [0.0, 0.0]) for text in texts], dtype=np.float32)

    def encode_query(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.query_inputs.append(list(texts))
        return np.asarray([self.vectors.get(text, [1.0, 0.0]) for text in texts], dtype=np.float32)

    def count_tokens(self, text: str) -> int:
        return len(text.split())


def _backend_for(chunks: list[CodeChunk], query: str) -> FakeEmbeddingBackend:
    vectors = {DENSE_QUERY_PREFIX + query: [1.0, 0.0]}
    for idx, chunk in enumerate(sorted(chunks, key=lambda item: item.file_path)):
        vectors[chunk.text] = [1.0, 0.0] if idx == 0 else [0.0, 1.0]
    return FakeEmbeddingBackend(vectors)


def _prime_dense_cache(index: RepoIndex, backend: FakeEmbeddingBackend, cache_dir: Path) -> None:
    DenseRetriever(
        index,
        backend=backend,
        candidate_fingerprint=candidate_fingerprint(index.chunks),
        cache_dir=cache_dir,
    )


def _result(chunk: CodeChunk, score: float) -> RetrievalResult:
    return RetrievalResult(chunk=chunk, score=score, explanation={})


def _chunk(file_path: str, symbol: str, chunk_type: str = "function", text: str | None = None) -> CodeChunk:
    return CodeChunk(
        chunk_id=f"{file_path}:{symbol}:{chunk_type}:1:3",
        file_path=file_path,
        chunk_type=chunk_type,
        symbol=symbol,
        start_line=1,
        end_line=3,
        text=text or symbol,
        metadata={},
    )
