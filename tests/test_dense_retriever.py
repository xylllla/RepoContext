from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from repo_context.dataset.schema import DatasetInstance, GoldSymbol
from repo_context.dense import (
    DENSE_DOCUMENT_REPRESENTATION_VERSION,
    DENSE_METHOD_ID,
    DENSE_QUERY_PREFIX,
    DenseRetriever,
    dense_cache_key,
)
from repo_context.evaluation.evaluator import EvaluationCase, evaluate_method, evaluate_methods
from repo_context.evaluation.metrics import (
    candidate_fingerprint,
    compute_candidate_file_coverage,
    compute_candidate_symbol_coverage,
)
from repo_context.index import RepoIndex
from repo_context.retrievers import make_retriever
from repo_context.schema import CodeChunk


def test_dense_cosine_ranking_prefers_closer_candidate(tmp_path: Path):
    backend = FakeEmbeddingBackend(
        {
            DENSE_QUERY_PREFIX + "find beta": [1.0, 0.0],
            "alpha code": [0.0, 1.0],
            "beta code": [1.0, 0.0],
        }
    )
    chunks = [_chunk("src/a.py", "alpha", text="alpha code"), _chunk("src/b.py", "beta", text="beta code")]

    results = DenseRetriever(_index(chunks), backend=backend, cache_dir=tmp_path).retrieve("find beta", top_k=2)

    assert results[0].chunk.symbol == "beta"
    assert results[0].score > results[1].score


def test_dense_uses_candidate_identity_tie_break(tmp_path: Path):
    backend = FakeEmbeddingBackend(
        {
            DENSE_QUERY_PREFIX + "same": [1.0, 0.0],
            "same score": [1.0, 0.0],
        }
    )
    chunks = [_chunk("src/z.py", "Zed", text="same score"), _chunk("src/a.py", "Alpha", text="same score")]

    results = DenseRetriever(_index(chunks), backend=backend, cache_dir=tmp_path).retrieve("same", top_k=2)

    assert [result.chunk.file_path for result in results] == ["src/a.py", "src/z.py"]


def test_dense_embedding_rows_map_to_correct_chunks(tmp_path: Path):
    backend = FakeEmbeddingBackend(
        {
            DENSE_QUERY_PREFIX + "target": [1.0, 0.0],
            "target code": [1.0, 0.0],
            "other code": [0.0, 1.0],
        }
    )
    chunks = [_chunk("src/b.py", "Target", text="target code"), _chunk("src/a.py", "Other", text="other code")]

    results = DenseRetriever(_index(chunks), backend=backend, cache_dir=tmp_path).retrieve("target", top_k=2)

    assert results[0].chunk.file_path == "src/b.py"
    assert results[0].chunk.symbol == "Target"


def test_dense_candidate_input_order_does_not_corrupt_cache_mapping(tmp_path: Path):
    backend = FakeEmbeddingBackend(
        {
            DENSE_QUERY_PREFIX + "target": [1.0, 0.0],
            "target code": [1.0, 0.0],
            "other code": [0.0, 1.0],
        }
    )
    chunks = [_chunk("src/a.py", "Other", text="other code"), _chunk("src/b.py", "Target", text="target code")]

    first = DenseRetriever(_index(chunks), backend=backend, cache_dir=tmp_path).retrieve("target", top_k=2)
    second = DenseRetriever(_index(list(reversed(chunks))), backend=backend, cache_dir=tmp_path).retrieve("target", top_k=2)

    assert first[0].chunk.compact_header() == second[0].chunk.compact_header()
    assert first[0].chunk.symbol == "Target"
    assert backend.encode_document_calls == 1


def test_dense_cache_hit_returns_same_embeddings(tmp_path: Path):
    backend = FakeEmbeddingBackend(
        {
            DENSE_QUERY_PREFIX + "target": [1.0, 0.0],
            "target code": [1.0, 0.0],
        }
    )
    chunks = [_chunk("src/a.py", "Target", text="target code")]

    first = DenseRetriever(_index(chunks), backend=backend, cache_dir=tmp_path)
    second = DenseRetriever(_index(chunks), backend=backend, cache_dir=tmp_path)

    assert first.cache_hit is False
    assert second.cache_hit is True
    assert np.allclose(first.embeddings, second.embeddings)
    assert backend.encode_document_calls == 1


def test_dense_cache_key_changes_for_required_identity_fields():
    base = _cache_metadata()

    for field, value in [
        ("candidate_fingerprint", "other-fingerprint"),
        ("model_id", "other-model"),
        ("document_representation_version", "other-version"),
        ("max_seq_length", 99),
    ]:
        changed = dict(base)
        changed[field] = value
        assert dense_cache_key(changed) != dense_cache_key(base)


def test_dense_invalid_cache_metadata_is_rejected(tmp_path: Path):
    backend = FakeEmbeddingBackend(
        {
            DENSE_QUERY_PREFIX + "target": [1.0, 0.0],
            "target code": [1.0, 0.0],
        }
    )
    chunks = [_chunk("src/a.py", "Target", text="target code")]
    first = DenseRetriever(_index(chunks), backend=backend, cache_dir=tmp_path)
    metadata_path = first.cache_paths.metadata_path
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["model_id"] = "wrong-model"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

    second = DenseRetriever(_index(chunks), backend=backend, cache_dir=tmp_path)

    assert second.cache_hit is False
    assert backend.encode_document_calls == 2


def test_dense_query_prefix_is_exact(tmp_path: Path):
    backend = FakeEmbeddingBackend({DENSE_QUERY_PREFIX + "find x": [1.0, 0.0], "x code": [1.0, 0.0]})

    DenseRetriever(_index([_chunk("src/x.py", "x", text="x code")]), backend=backend, cache_dir=tmp_path).retrieve(
        "find x", top_k=1
    )

    assert backend.query_inputs == [[DENSE_QUERY_PREFIX + "find x"]]


def test_dense_candidate_representation_is_exact_chunk_text(tmp_path: Path):
    backend = FakeEmbeddingBackend({DENSE_QUERY_PREFIX + "find x": [1.0, 0.0], "return x": [1.0, 0.0]})
    chunk = _chunk(
        "src/x.py",
        "X.symbol",
        text="return x",
        metadata={"calls": ["hidden_dependency"], "imports": ["hidden_import"]},
    )

    DenseRetriever(_index([chunk]), backend=backend, cache_dir=tmp_path).retrieve("find x", top_k=1)

    assert backend.document_inputs == [["return x"]]


def test_dense_does_not_use_metadata_calls_or_imports(tmp_path: Path):
    backend = FakeEmbeddingBackend(
        {
            DENSE_QUERY_PREFIX + "hidden_dependency": [1.0, 0.0],
            "plain code": [0.0, 1.0],
        }
    )
    chunk = _chunk(
        "src/a.py",
        "Alpha",
        text="plain code",
        metadata={"calls": ["hidden_dependency"], "imports": ["hidden_import"]},
    )

    result = DenseRetriever(_index([chunk]), backend=backend, cache_dir=tmp_path).retrieve(
        "hidden_dependency", top_k=1
    )[0]

    assert result.score == 0.0
    assert "hidden_dependency" not in backend.document_inputs[0][0]


def test_dense_evaluator_preserves_candidate_fingerprint(tmp_path: Path):
    backend = FakeEmbeddingBackend(
        {
            DENSE_QUERY_PREFIX + "Find A.foo": [1.0, 0.0],
            "def foo(): pass": [1.0, 0.0],
        }
    )
    chunks = [_chunk("src/a.py", "A.foo", "function", text="def foo(): pass")]
    case = _evaluation_case(chunks)

    record = evaluate_method(case, "dense_coderank", top_k=1, dense_backend=backend, dense_cache_dir=tmp_path)

    assert record["candidate_fingerprint"] == candidate_fingerprint(chunks)
    assert record["dense_diagnostics"]["candidate_count"] == 1
    assert record["retrieved"][0]["symbol"] == "A.foo"


def test_dense_method_config_uses_canonical_coderank_identity(tmp_path: Path):
    backend = FakeEmbeddingBackend({})
    results = evaluate_methods([], ["dense", "dense_coderank"], cache_dir=Path("."), dense_backend=backend)

    for requested in ("dense", "dense_coderank"):
        assert results[requested]["requested_method"] == requested
        assert results[requested]["method"] == DENSE_METHOD_ID
        assert results[requested]["method_id"] == DENSE_METHOD_ID
        assert results[requested]["display_name"] == "Dense (CodeRankEmbed)"
        assert results[requested]["method_config"]["query_prefix"] == DENSE_QUERY_PREFIX
        assert results[requested]["method_config"]["document_representation"] == "CodeChunk.text"


def test_classical_methods_work_without_dense_backend():
    index = _index([_chunk("src/a.py", "Alpha", text="alpha")])

    for method in ("random", "path", "bm25", "structure"):
        assert make_retriever(method, index).retrieve("alpha", top_k=1)


class FakeEmbeddingBackend:
    model_id = "fake-code-embed"
    model_revision = "fake-revision"
    max_seq_length = 5
    device = "cpu"
    embedding_dimension = 2

    def __init__(self, vectors: dict[str, list[float]]):
        self.vectors = vectors
        self.document_inputs: list[list[str]] = []
        self.query_inputs: list[list[str]] = []
        self.encode_document_calls = 0

    def encode_documents(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.document_inputs.append(list(texts))
        self.encode_document_calls += 1
        return np.asarray([self.vectors.get(text, [0.0, 0.0]) for text in texts], dtype=np.float32)

    def encode_query(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.query_inputs.append(list(texts))
        return np.asarray([self.vectors.get(text, [0.0, 0.0]) for text in texts], dtype=np.float32)

    def count_tokens(self, text: str) -> int:
        return len(text.split())


def _index(chunks: list[CodeChunk]) -> RepoIndex:
    return RepoIndex(Path("."), chunks)


def _chunk(
    file_path: str,
    symbol: str,
    chunk_type: str = "function",
    text: str = "",
    metadata: dict | None = None,
) -> CodeChunk:
    return CodeChunk(
        chunk_id=f"{file_path}:{symbol}:{chunk_type}:1:3",
        file_path=file_path,
        chunk_type=chunk_type,
        symbol=symbol,
        start_line=1,
        end_line=3,
        text=text or symbol,
        metadata=metadata if metadata is not None else {},
    )


def _gold(file_path: str, symbol: str, symbol_type: str) -> GoldSymbol:
    return GoldSymbol(file=file_path, symbol=symbol, symbol_type=symbol_type, start_line=1, end_line=3)


def _evaluation_case(chunks: list[CodeChunk]) -> EvaluationCase:
    instance = DatasetInstance(
        schema_version="0.2",
        instance_id="dense-fixture",
        source="unit-test",
        repo="local/repo",
        base_commit="abc123",
        problem_statement="Find A.foo",
        query="Find A.foo",
        gold_edit_files=["src/a.py"],
        gold_edit_symbols=[_gold("src/a.py", "A.foo", "function")],
        symbol_gold_status="complete",
    )
    return EvaluationCase(
        instance=instance,
        repo_path=Path("."),
        candidates=chunks,
        index=_index(chunks),
        candidate_fingerprint=candidate_fingerprint(chunks),
        candidate_file_coverage=compute_candidate_file_coverage(chunks, instance.gold_edit_files),
        candidate_symbol_coverage=compute_candidate_symbol_coverage(chunks, instance.gold_edit_symbols),
    )


def _cache_metadata() -> dict:
    return {
        "model_id": "fake-code-embed",
        "model_revision": "fake-revision",
        "candidate_fingerprint": "candidate-fingerprint",
        "candidate_count": 1,
        "candidate_identities": [["src/a.py", "A.foo", "function", 1, 3]],
        "document_fingerprint": "document-fingerprint",
        "document_representation": "CodeChunk.text",
        "document_representation_version": DENSE_DOCUMENT_REPRESENTATION_VERSION,
        "max_seq_length": 5,
        "normalize_embeddings": True,
    }
