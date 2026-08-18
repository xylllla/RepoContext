from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from repo_context.dataset.repository import prepare_repository
from repo_context.dataset.schema import DatasetInstance
from repo_context.dense import (
    DENSE_DEFAULT_BATCH_SIZE,
    DENSE_DEFAULT_CACHE_DIR,
    DENSE_MODEL_ID,
    SentenceTransformerEmbeddingBackend,
    dense_method_config,
    is_dense_method,
)
from repo_context.hybrid import hybrid_method_config, is_hybrid_method
from repo_context.index import RepoIndex
from repo_context.retrievers import PathRetriever, RetrievalResult, StructureAwareRetriever, make_retriever
from repo_context.text import BM25_DEFAULT_B, BM25_DEFAULT_K1

from .metrics import (
    RetrievedChunk,
    candidate_fingerprint,
    compute_candidate_file_coverage,
    compute_candidate_symbol_coverage,
    compute_file_metrics,
    compute_symbol_metrics,
)


@dataclass(frozen=True)
class EvaluationCase:
    instance: DatasetInstance
    repo_path: Path
    candidates: list[Any]
    index: RepoIndex
    candidate_fingerprint: str
    candidate_file_coverage: dict[str, Any]
    candidate_symbol_coverage: dict[str, Any]


class EvaluationError(RuntimeError):
    pass


def prepare_evaluation_case(
    instance: DatasetInstance,
    cache_dir: str | Path,
    git_timeout: int = 300,
) -> EvaluationCase:
    repo_result = prepare_repository(instance.repo, instance.base_commit, cache_dir=cache_dir, timeout=git_timeout)
    if not repo_result.ok or repo_result.path is None:
        raise EvaluationError(
            f"repository preparation failed for {instance.instance_id}: "
            f"{repo_result.status}: {repo_result.reason}"
        )
    index = RepoIndex.build(repo_result.path)
    return EvaluationCase(
        instance=instance,
        repo_path=repo_result.path,
        candidates=index.chunks,
        index=index,
        candidate_fingerprint=candidate_fingerprint(index.chunks),
        candidate_file_coverage=compute_candidate_file_coverage(index.chunks, instance.gold_edit_files),
        candidate_symbol_coverage=compute_candidate_symbol_coverage(index.chunks, instance.gold_edit_symbols),
    )


def evaluate_methods(
    instances: list[DatasetInstance],
    methods: list[str],
    cache_dir: str | Path,
    top_k: int = 5,
    git_timeout: int = 300,
    seed: int = 42,
    dense_backend: Any | None = None,
    dense_cache_dir: str | Path = DENSE_DEFAULT_CACHE_DIR,
    dense_batch_size: int = DENSE_DEFAULT_BATCH_SIZE,
    dense_device: str | None = None,
    dense_model_id: str = DENSE_MODEL_ID,
) -> dict[str, dict[str, Any]]:
    method_records: dict[str, list[dict[str, Any]]] = {method: [] for method in methods}
    method_configs: dict[str, dict[str, Any] | None] = {method: None for method in methods}
    shared_dense_backend = dense_backend
    if (
        shared_dense_backend is None
        and any(is_dense_method(method) or is_hybrid_method(method) for method in methods)
        and instances
    ):
        shared_dense_backend = SentenceTransformerEmbeddingBackend(model_id=dense_model_id, device=dense_device)
    cases = [prepare_evaluation_case(instance, cache_dir=cache_dir, git_timeout=git_timeout) for instance in instances]
    for case in cases:
        for method in methods:
            record = evaluate_method(
                case,
                method,
                top_k=top_k,
                seed=seed,
                dense_backend=shared_dense_backend,
                dense_cache_dir=dense_cache_dir,
                dense_batch_size=dense_batch_size,
                dense_device=dense_device,
                dense_model_id=dense_model_id,
            )
            runtime_config = record.pop("_runtime_method_config", None)
            if runtime_config is not None and method_configs[method] is None:
                method_configs[method] = runtime_config
            method_records[method].append(record)
    results: dict[str, dict[str, Any]] = {}
    for method in methods:
        config = method_configs[method] or _method_config(
            method,
            seed,
            dense_backend=shared_dense_backend,
            dense_batch_size=dense_batch_size,
            dense_device=dense_device,
            dense_model_id=dense_model_id,
        )
        canonical_method_id = config["method_id"]
        results[method] = {
            "evaluation_protocol_version": "0.1",
            "method": canonical_method_id,
            "requested_method": method,
            "method_id": canonical_method_id,
            "display_name": config["display_name"],
            "method_family": config["family"],
            "method_config": config,
            "top_k": top_k,
            "random_note": _random_note(method),
            "aggregate": _aggregate(method_records[method]),
            "tasks": method_records[method],
        }
    return results


def evaluate_method(
    case: EvaluationCase,
    method: str,
    top_k: int = 5,
    seed: int = 42,
    dense_backend: Any | None = None,
    dense_cache_dir: str | Path = DENSE_DEFAULT_CACHE_DIR,
    dense_batch_size: int = DENSE_DEFAULT_BATCH_SIZE,
    dense_device: str | None = None,
    dense_model_id: str = DENSE_MODEL_ID,
) -> dict[str, Any]:
    retriever = make_retriever(
        method,
        case.index,
        seed=seed,
        dense_backend=dense_backend,
        dense_cache_dir=dense_cache_dir,
        dense_batch_size=dense_batch_size,
        dense_device=dense_device,
        dense_model_id=dense_model_id,
        candidate_fingerprint=case.candidate_fingerprint,
    )
    results = retriever.retrieve(case.instance.query, top_k=top_k)
    retrieved = [_retrieved_chunk(result) for result in results]
    file_metrics = compute_file_metrics(retrieved, case.instance.gold_edit_files)

    record: dict[str, Any] = {
        "instance_id": case.instance.instance_id,
        "repo": case.instance.repo,
        "base_commit": case.instance.base_commit,
        "candidate_count": len(case.candidates),
        "candidate_fingerprint": case.candidate_fingerprint,
        "candidate_file_coverage": case.candidate_file_coverage,
        "candidate_symbol_coverage": case.candidate_symbol_coverage,
        "gold_edit_files": list(case.instance.gold_edit_files),
        "gold_edit_symbols": [symbol.to_dict() for symbol in case.instance.gold_edit_symbols],
        "symbol_gold_status": case.instance.symbol_gold_status,
        "difficulty": case.instance.difficulty.to_dict(),
        "retrieved": [_retrieval_record(rank, result) for rank, result in enumerate(results, start=1)],
        "file_metrics": file_metrics,
        "symbol_metrics": {},
    }

    if case.instance.symbol_gold_status == "complete":
        record["symbol_metrics"] = compute_symbol_metrics(retrieved, case.instance.gold_edit_symbols)
    elif case.instance.symbol_gold_status == "partial":
        record["partial_symbol_metrics"] = compute_symbol_metrics(retrieved, case.instance.gold_edit_symbols)
    if is_dense_method(method):
        record["dense_diagnostics"] = getattr(retriever, "last_diagnostics", {})
        method_config = getattr(retriever, "method_config", None)
        if callable(method_config):
            record["_runtime_method_config"] = method_config()
    elif is_hybrid_method(method):
        hybrid_diagnostics = getattr(retriever, "last_diagnostics", {})
        record["hybrid_diagnostics"] = hybrid_diagnostics
        record["dense_diagnostics"] = hybrid_diagnostics.get("dense_diagnostics", {})
        method_config = getattr(retriever, "method_config", None)
        if callable(method_config):
            record["_runtime_method_config"] = method_config(bm25_config=_method_config("bm25", seed))
    return record


def _retrieved_chunk(result: RetrievalResult) -> RetrievedChunk:
    chunk = result.chunk
    return RetrievedChunk(
        file_path=chunk.file_path,
        symbol=chunk.symbol,
        chunk_type=chunk.chunk_type,
        start_line=chunk.start_line,
        end_line=chunk.end_line,
        score=float(result.score),
    )


def _retrieval_record(rank: int, result: RetrievalResult) -> dict[str, Any]:
    chunk = result.chunk
    item = {
        "rank": rank,
        "file": chunk.file_path,
        "symbol": chunk.symbol,
        "chunk_type": chunk.chunk_type,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "score": float(result.score),
    }
    if result.explanation:
        item["explanation"] = result.explanation
    return item


def _aggregate(records: list[dict[str, Any]]) -> dict[str, Any]:
    from .metrics import aggregate_evaluation_records

    return aggregate_evaluation_records(records)


def _random_note(method: str) -> str | None:
    if method.lower() != "random":
        return None
    return "Random baseline is deterministic for the same seed, query, and candidate fingerprint."


def _method_config(
    method: str,
    seed: int,
    *,
    dense_backend: Any | None = None,
    dense_batch_size: int = DENSE_DEFAULT_BATCH_SIZE,
    dense_device: str | None = None,
    dense_model_id: str = DENSE_MODEL_ID,
) -> dict[str, Any]:
    method = method.lower()
    if method == "random":
        return {
            "method_id": "random",
            "display_name": "Random",
            "family": "random",
            "seed": seed,
            "deterministic_algorithm": (
                "sort candidates by file_path, symbol, chunk_type, start_line, end_line; "
                "derive random seed from SHA-256(global_seed + query); shuffle with random.Random"
            ),
            "tie_break": "not applicable after deterministic shuffle over sorted candidate identities",
        }
    if method == "path":
        return {
            "method_id": "path",
            "display_name": "Path/Symbol Matching",
            "family": "lexical-path-symbol",
            "tokenization": "repo_context.text.tokenize",
            "fields": ["file_path", "symbol"],
            "scoring_rule": (
                f"{PathRetriever.PATH_WEIGHT} * query/path token overlap + "
                f"{PathRetriever.SYMBOL_WEIGHT} * query/symbol token overlap"
            ),
            "tie_break": "score descending, then candidate identity ascending",
        }
    if method == "bm25":
        return {
            "method_id": "bm25",
            "display_name": "BM25",
            "family": "lexical-bm25",
            "tokenization": "repo_context.text.tokenize",
            "indexed_fields": ["file_path", "chunk_type", "symbol", "text"],
            "k1": BM25_DEFAULT_K1,
            "b": BM25_DEFAULT_B,
            "idf_variant": "log(1 + (N - df + 0.5) / (df + 0.5))",
            "document_length": "number of repo_context.text.tokenize tokens in indexed document",
            "score_formula": "sum over query tokens: idf(term) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / avgdl))",
            "representation_note": "AST-derived imports/calls are not injected into the BM25 baseline document.",
            "tie_break": "score descending, then candidate identity ascending",
        }
    if method in {"structure", "repocontext"}:
        return {
            "method_id": "structure",
            "display_name": "RepoContext-v0",
            "family": "structure-aware",
            "bm25_component": True,
            "tokenization": "repo_context.text.tokenize",
            "indexed_fields": ["file_path", "chunk_type", "symbol", "calls", "imports", "methods", "text"],
            "signals": {
                "bm25": "BM25 over structure document",
                "path": f"{StructureAwareRetriever.PATH_WEIGHT} * query/path token overlap",
                "symbol": f"{StructureAwareRetriever.SYMBOL_WEIGHT} * query/symbol token overlap",
                "dependency": (
                    f"{StructureAwareRetriever.CALL_WEIGHT} * query/call token overlap + "
                    f"{StructureAwareRetriever.IMPORT_WEIGHT} * query/import token overlap"
                ),
                "compact_bonus": (
                    f"{StructureAwareRetriever.COMPACT_BONUS} if line_count <= "
                    f"{StructureAwareRetriever.COMPACT_MAX_LINES} else 0"
                ),
                "type_prior": dict(StructureAwareRetriever.TYPE_PRIOR),
            },
            "score_formula": "(bm25 + path + symbol + dependency + compact_bonus) * type_prior",
            "tie_break": "score descending, then candidate identity ascending",
        }
    if is_dense_method(method):
        return dense_method_config(
            dense_backend,
            batch_size=dense_batch_size,
            requested_device=dense_device,
            model_id=dense_model_id,
        )
    if is_hybrid_method(method):
        return hybrid_method_config(
            dense_config=dense_method_config(
                dense_backend,
                batch_size=dense_batch_size,
                requested_device=dense_device,
                model_id=dense_model_id,
            ),
            bm25_config=_method_config("bm25", seed),
        )
    raise ValueError(f"Unknown retrieval method: {method}")
