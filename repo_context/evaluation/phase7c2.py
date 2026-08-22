from __future__ import annotations

import hashlib
import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from repo_context.dataset.schema import DatasetInstance, load_dataset_instances_jsonl, normalize_repo_path
from repo_context.dense import (
    DENSE_DOCUMENT_REPRESENTATION,
    DENSE_DOCUMENT_REPRESENTATION_VERSION,
    DENSE_NORMALIZE_EMBEDDINGS,
    DenseEmbeddingCache,
    EmbeddingBackend,
    _document_fingerprint,
    _identity_as_list,
    _normalize_rows,
)
from repo_context.evaluation.evaluator import EvaluationCase, prepare_evaluation_case
from repo_context.evaluation.metrics import (
    RetrievedChunk,
    aggregate_evaluation_records,
    compute_file_metrics,
    compute_symbol_metrics,
)
from repo_context.evaluation.phase7a import DenseCacheAudit, audit_dense_cache
from repo_context.evaluation.phase7b import sha256_file
from repo_context.hybrid import RRF_K, RRF_SOURCE_DEPTH, HybridRetriever
from repo_context.repocontext_v1 import (
    RepoContextV1Parameters,
    RepoContextV1Retriever,
    StageOneRetriever,
)
from repo_context.retrievers import RetrievalResult, candidate_identity
from repo_context.structure_graph import StructuralGraph, build_structure_graph, graph_signature_sha256

PHASE = "7C.2"
EXPECTED_DEV_TASK_COUNT = 30
EXPECTED_COMPLETE_SYMBOL_TASK_COUNT = 21
PRE_METRIC_COMMIT = "6f6a5b2a946fc32e20cb08ef6031682ec3f72241"
PRE_METRIC_TAG = "repocontext-v1-pre-metric"
FROZEN_DESIGN_SHA256 = "5bd9aabeaf5afcf6085e6f2f84e5f7a3c9df3742d25ea4ec251929a74147ad21"
FROZEN_SPEC_SHA256 = "3b6f637cebf9778df43c5a9639af8699a317d86c65ca7daa553cbc4581f65aaf"
FROZEN_EVIDENCE_SHA256 = "005c11d7493fbfdd2bd40049363d2d7c6a31ea5da3a4f34c2722ea33720dc483"
FROZEN_GRAPH_STATS_SHA256 = "952e78fdbf4890a8f6410a5ff85c0838460251bfe29123ebbea18ab5ba9da7a8"
FROZEN_HYBRID_SHA256 = "7f8bb302a6b9f5afc95de3c68cb4d3896b2b7230a1a61f5781b1f6e41642892b"

SELECTION_CRITERIA = (
    ("file", "FileMRR@5"),
    ("file", "FileHit@5"),
    ("file", "FileRecall@5"),
    ("symbol_complete", "SymbolMRR@5"),
    ("symbol_complete", "SymbolHit@5"),
    ("symbol_complete", "SymbolRecall@5"),
)


@dataclass(frozen=True)
class FrozenGridConfiguration:
    config_id: str
    grid_order: int
    k_seed: int
    lambda_struct: float
    lambda_role: float

    @property
    def parameters(self) -> RepoContextV1Parameters:
        return RepoContextV1Parameters(
            k_seed=self.k_seed,
            lambda_struct=self.lambda_struct,
            lambda_role=self.lambda_role,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_id": self.config_id,
            "grid_order": self.grid_order,
            "parameters": self.parameters.to_dict(),
        }


FROZEN_GRID = (
    FrozenGridConfiguration("G1", 1, 10, 0.25, 0.1),
    FrozenGridConfiguration("G2", 2, 10, 0.25, 0.2),
    FrozenGridConfiguration("G3", 3, 10, 0.5, 0.1),
    FrozenGridConfiguration("G4", 4, 10, 0.5, 0.2),
    FrozenGridConfiguration("G5", 5, 20, 0.25, 0.1),
    FrozenGridConfiguration("G6", 6, 20, 0.25, 0.2),
    FrozenGridConfiguration("G7", 7, 20, 0.5, 0.1),
    FrozenGridConfiguration("G8", 8, 20, 0.5, 0.2),
)


class FrozenStageOneRetriever(StageOneRetriever):
    def __init__(self, results: list[RetrievalResult]):
        self.results = results
        self.call_count = 0

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        self.call_count += 1
        return list(self.results[:top_k])


def load_phase7c2_dev30(dataset_path: str | Path) -> list[DatasetInstance]:
    path = Path(dataset_path)
    if path.name.lower() == "test.jsonl":
        raise ValueError("Phase 7C.2 refuses Test90 input.")
    instances = load_dataset_instances_jsonl(path)
    if len(instances) != EXPECTED_DEV_TASK_COUNT:
        raise ValueError(
            f"Phase 7C.2 expects exactly Dev30, got {len(instances)} rows from {path}."
        )
    return instances


def validate_frozen_grid(configurations: Iterable[FrozenGridConfiguration]) -> None:
    observed = tuple(configurations)
    if observed != FROZEN_GRID:
        raise ValueError("Phase 7C.2 accepts exactly the eight frozen configurations in G1-G8 order.")


def verify_pre_metric_snapshot(
    *,
    design_path: str | Path,
    spec_path: str | Path,
    evidence_path: str | Path,
    graph_stats_path: str | Path,
) -> dict[str, Any]:
    commit = _git_output(["rev-parse", "HEAD"])
    tags = _git_output(["tag", "--points-at", "HEAD"]).splitlines()
    observed = {
        "design_sha256": sha256_file(design_path),
        "spec_sha256": sha256_file(spec_path),
        "phase7a_evidence_manifest_sha256": sha256_file(evidence_path),
        "phase7c1_graph_stats_sha256": sha256_file(graph_stats_path),
    }
    expected = {
        "design_sha256": FROZEN_DESIGN_SHA256,
        "spec_sha256": FROZEN_SPEC_SHA256,
        "phase7a_evidence_manifest_sha256": FROZEN_EVIDENCE_SHA256,
        "phase7c1_graph_stats_sha256": FROZEN_GRAPH_STATS_SHA256,
    }
    mismatches = {
        key: {"expected": expected[key], "observed": value}
        for key, value in observed.items()
        if value != expected[key]
    }
    if commit != PRE_METRIC_COMMIT:
        mismatches["pre_metric_commit"] = {
            "expected": PRE_METRIC_COMMIT,
            "observed": commit,
        }
    if PRE_METRIC_TAG not in tags:
        mismatches["pre_metric_tag"] = {
            "expected": PRE_METRIC_TAG,
            "observed": tags,
        }
    if mismatches:
        raise ValueError(f"Pre-metric snapshot verification failed: {mismatches}")
    return {
        "git_commit": commit,
        "git_tags_at_head": tags,
        **observed,
        "status": "PASS",
    }


def load_frozen_graph_signatures(path: str | Path) -> dict[str, str]:
    records = _read_jsonl(path)
    signatures = {
        record["instance_id"]: record["graph_signature_sha256"]
        for record in records
    }
    if len(records) != EXPECTED_DEV_TASK_COUNT or len(signatures) != EXPECTED_DEV_TASK_COUNT:
        raise ValueError("Frozen Phase 7C.1 graph signature file must contain exactly 30 tasks.")
    return signatures


def load_frozen_hybrid_reference(path: str | Path) -> dict[str, Any]:
    if sha256_file(path) != FROZEN_HYBRID_SHA256:
        raise ValueError("Frozen Phase 7A Hybrid artifact SHA-256 mismatch.")
    result = json.loads(Path(path).read_text(encoding="utf-8"))
    if len(result.get("tasks", [])) != EXPECTED_DEV_TASK_COUNT:
        raise ValueError("Frozen Phase 7A Hybrid artifact must contain exactly 30 Dev tasks.")
    config = result.get("method_config", {})
    if config.get("rrf_k") != RRF_K or config.get("source_depth") != RRF_SOURCE_DEPTH:
        raise ValueError("Frozen Hybrid RRF parameters differ from k=60/source depth=100.")
    return result


def combine_dense_cache_audits(audits: Iterable[DenseCacheAudit]) -> DenseCacheAudit:
    items = list(audits)
    return DenseCacheAudit(
        dense_cache_available_tasks=sum(item.dense_cache_available_tasks for item in items),
        dense_cache_valid_tasks=sum(item.dense_cache_valid_tasks for item in items),
        cache_miss_instance_ids=[value for item in items for value in item.cache_miss_instance_ids],
        fingerprint_mismatch_instance_ids=[
            value for item in items for value in item.fingerprint_mismatch_instance_ids
        ],
        records=[record for item in items for record in item.records],
    )


def reconcile_cross_platform_symlink_cache(
    case: EvaluationCase,
    backend: EmbeddingBackend,
    *,
    source_cache_path: str | Path,
    target_cache_dir: str | Path,
    batch_size: int,
) -> dict[str, Any]:
    source_path = Path(source_cache_path)
    source_metadata = json.loads(
        (source_path / "metadata.json").read_text(encoding="utf-8")
    )
    source_embeddings = np.asarray(
        np.load(source_path / "embeddings.npy"),
        dtype=np.float32,
    )
    if source_embeddings.shape[0] != source_metadata.get("candidate_count"):
        raise ValueError("Frozen source cache row count does not match its metadata.")
    for key, expected in (
        ("model_id", backend.model_id),
        ("model_revision", backend.model_revision),
        ("max_seq_length", backend.max_seq_length),
        ("normalize_embeddings", DENSE_NORMALIZE_EMBEDDINGS),
        ("document_representation_version", DENSE_DOCUMENT_REPRESENTATION_VERSION),
    ):
        if source_metadata.get(key) != expected:
            raise ValueError(
                f"Frozen source cache metadata mismatch for {key}: "
                f"{source_metadata.get(key)!r} != {expected!r}"
            )

    ordered_chunks = sorted(case.index.chunks, key=candidate_identity)
    current_identities = [candidate_identity(chunk) for chunk in ordered_chunks]
    source_identities = [tuple(identity) for identity in source_metadata["candidate_identities"]]
    source_index = {identity: index for index, identity in enumerate(source_identities)}
    if len(source_index) != len(source_identities):
        raise ValueError("Frozen source cache contains duplicate candidate identities.")

    source_only = sorted(set(source_identities) - set(current_identities))
    current_only = sorted(set(current_identities) - set(source_identities))
    changed_source_paths = {str(identity[0]) for identity in source_only}
    changed_current_paths = {str(identity[0]) for identity in current_only}
    if (
        not source_only
        or not current_only
        or changed_source_paths != changed_current_paths
        or any("/symlink/" not in normalize_repo_path(path) for path in changed_current_paths)
        or any(str(identity[2]) != "file" for identity in current_only)
    ):
        raise ValueError(
            "Cache reconciliation is restricted to the audited Windows Git-symlink fallback shape."
        )

    missing_chunks = [
        chunk
        for chunk in ordered_chunks
        if candidate_identity(chunk) not in source_index
    ]
    encoded = backend.encode_documents(
        [chunk.text for chunk in missing_chunks],
        batch_size=batch_size,
    )
    encoded = _normalize_rows(np.asarray(encoded, dtype=np.float32))
    if encoded.shape[0] != len(missing_chunks):
        raise ValueError("Reconciliation encoder returned the wrong number of rows.")

    embedding_dimension = int(source_embeddings.shape[1])
    if encoded.ndim != 2 or int(encoded.shape[1]) != embedding_dimension:
        raise ValueError("Reconciliation embedding dimension differs from the frozen cache.")
    reconciled = np.empty((len(ordered_chunks), embedding_dimension), dtype=np.float32)
    encoded_by_identity = {
        candidate_identity(chunk): encoded[index]
        for index, chunk in enumerate(missing_chunks)
    }
    reused_row_count = 0
    for index, chunk in enumerate(ordered_chunks):
        identity = candidate_identity(chunk)
        source_row = source_index.get(identity)
        if source_row is None:
            reconciled[index] = encoded_by_identity[identity]
        else:
            reconciled[index] = source_embeddings[source_row]
            reused_row_count += 1

    documents = [chunk.text for chunk in ordered_chunks]
    target_metadata = {
        "model_id": backend.model_id,
        "model_revision": backend.model_revision,
        "candidate_fingerprint": case.candidate_fingerprint,
        "candidate_count": len(ordered_chunks),
        "candidate_identities": [_identity_as_list(chunk) for chunk in ordered_chunks],
        "document_fingerprint": _document_fingerprint(documents),
        "document_representation": DENSE_DOCUMENT_REPRESENTATION,
        "document_representation_version": DENSE_DOCUMENT_REPRESENTATION_VERSION,
        "max_seq_length": backend.max_seq_length,
        "normalize_embeddings": DENSE_NORMALIZE_EMBEDDINGS,
    }
    target_paths = DenseEmbeddingCache(target_cache_dir).save(target_metadata, reconciled)
    return {
        "instance_id": case.instance.instance_id,
        "repo": case.instance.repo,
        "reason": "windows_git_symlink_fallback_candidate_identity",
        "source_cache_path": source_path.as_posix(),
        "source_candidate_fingerprint": source_metadata["candidate_fingerprint"],
        "target_cache_path": target_paths.path.as_posix(),
        "target_candidate_fingerprint": case.candidate_fingerprint,
        "candidate_count": len(ordered_chunks),
        "reused_frozen_embedding_rows": reused_row_count,
        "newly_encoded_embedding_rows": len(missing_chunks),
        "source_only_candidate_identities": [list(identity) for identity in source_only],
        "target_only_candidate_identities": [list(identity) for identity in current_only],
        "model_id": backend.model_id,
        "model_revision": backend.model_revision,
        "candidate_universe_changed": False,
        "dense_or_hybrid_semantics_changed": False,
    }


def stage_one_fingerprint(results: list[RetrievalResult]) -> str:
    payload = [
        {
            "identity": list(candidate_identity(result.chunk)),
            "score": float(result.score).hex(),
        }
        for result in results
    ]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def serialize_stage_one(results: list[RetrievalResult]) -> list[dict[str, Any]]:
    return [
        {
            "identity": list(candidate_identity(result.chunk)),
            "score": float(result.score),
            "explanation": dict(result.explanation),
        }
        for result in results
    ]


def restore_stage_one(
    serialized: list[dict[str, Any]],
    case: EvaluationCase,
) -> list[RetrievalResult]:
    chunks = {candidate_identity(chunk): chunk for chunk in case.index.chunks}
    restored: list[RetrievalResult] = []
    for item in serialized:
        identity = tuple(item["identity"])
        chunk = chunks.get(identity)
        if chunk is None:
            raise ValueError(f"Serialized Stage-1 candidate is absent from RepoIndex: {identity}")
        restored.append(
            RetrievalResult(
                chunk=chunk,
                score=float(item["score"]),
                explanation=dict(item.get("explanation", {})),
            )
        )
    return restored


def evaluate_ranking(
    case: EvaluationCase,
    results: list[RetrievalResult],
    *,
    graph_signature: str,
    stage_one_reference: dict[str, Any],
    config: FrozenGridConfiguration | None,
) -> dict[str, Any]:
    retrieved_chunks = [_retrieved_chunk(result) for result in results]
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
        "graph_signature_sha256": graph_signature,
        "stage_one_reference": dict(stage_one_reference),
        "retrieved": [
            _retrieval_record(rank, result)
            for rank, result in enumerate(results, start=1)
        ],
        "file_metrics": compute_file_metrics(retrieved_chunks, case.instance.gold_edit_files),
        "gold_file_ranks": _gold_file_ranks(results, case.instance.gold_edit_files),
        "symbol_metrics": {},
        "gold_complete_symbol_ranks": None,
    }
    if config is not None:
        record["config_id"] = config.config_id
        record["parameters"] = config.parameters.to_dict()
    if case.instance.symbol_gold_status == "complete":
        record["symbol_metrics"] = compute_symbol_metrics(
            retrieved_chunks,
            case.instance.gold_edit_symbols,
        )
        record["gold_complete_symbol_ranks"] = _gold_symbol_ranks(
            results,
            case.instance.gold_edit_symbols,
        )
    elif case.instance.symbol_gold_status == "partial":
        record["partial_symbol_metrics"] = compute_symbol_metrics(
            retrieved_chunks,
            case.instance.gold_edit_symbols,
        )
    return record


def build_grid_result(
    config: FrozenGridConfiguration,
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    aggregate = aggregate_evaluation_records(records)
    denominator = aggregate["symbol_complete"]["task_count"]
    if denominator != EXPECTED_COMPLETE_SYMBOL_TASK_COUNT:
        raise ValueError(
            f"Complete-symbol denominator must be 21, got {denominator} for {config.config_id}."
        )
    return {
        **config.to_dict(),
        "variant": "V1",
        "complete_symbol_denominator": denominator,
        "aggregate": aggregate,
        "tasks": records,
    }


def select_grid_winner(grid_results: list[dict[str, Any]]) -> dict[str, Any]:
    validate_grid_result_order(grid_results)
    survivors = list(grid_results)
    trace: list[dict[str, Any]] = []
    for section, metric in SELECTION_CRITERIA:
        best = max(_selection_metric(result, section, metric) for result in survivors)
        survivors = [
            result
            for result in survivors
            if _selection_metric(result, section, metric) == best
        ]
        trace.append(
            {
                "criterion": metric,
                "metric_scope": section,
                "best_value": best,
                "surviving_configuration_ids": [result["config_id"] for result in survivors],
            }
        )
        if len(survivors) == 1:
            break
    if len(survivors) > 1:
        survivors.sort(key=lambda result: int(result["grid_order"]))
        winner = survivors[0]
        trace.append(
            {
                "criterion": "earlier_frozen_grid_order",
                "best_value": winner["grid_order"],
                "surviving_configuration_ids": [winner["config_id"]],
            }
        )
    else:
        winner = survivors[0]
    return {
        "selected_configuration_id": winner["config_id"],
        "selected_grid_order": winner["grid_order"],
        "selection_key_values": selection_key_values(winner),
        "tie_breaking_path": trace,
    }


def validate_grid_result_order(grid_results: list[dict[str, Any]]) -> None:
    expected = [(config.config_id, config.grid_order, config.parameters.to_dict()) for config in FROZEN_GRID]
    observed = [
        (result.get("config_id"), result.get("grid_order"), result.get("parameters"))
        for result in grid_results
    ]
    if observed != expected:
        raise ValueError("Grid results must contain exactly G1-G8 in frozen order and no ninth configuration.")


def selection_key_values(result: dict[str, Any]) -> dict[str, float]:
    return {
        metric: _selection_metric(result, section, metric)
        for section, metric in SELECTION_CRITERIA
    }


def audit_shared_task_inputs(grid_results: list[dict[str, Any]]) -> dict[str, Any]:
    validate_grid_result_order(grid_results)
    tasks_by_config = {
        result["config_id"]: {task["instance_id"]: task for task in result["tasks"]}
        for result in grid_results
    }
    instance_ids = [task["instance_id"] for task in grid_results[0]["tasks"]]
    mismatches: list[dict[str, Any]] = []
    for instance_id in instance_ids:
        tasks = [tasks_by_config[config.config_id][instance_id] for config in FROZEN_GRID]
        stage_one = {
            task["stage_one_reference"]["stage_one_fingerprint_sha256"]
            for task in tasks
        }
        graphs = {task["graph_signature_sha256"] for task in tasks}
        if len(stage_one) != 1 or len(graphs) != 1:
            mismatches.append(
                {
                    "instance_id": instance_id,
                    "stage_one_fingerprints": sorted(stage_one),
                    "graph_signatures": sorted(graphs),
                }
            )
    return {
        "status": "PASS" if not mismatches else "FAIL",
        "task_count": len(instance_ids),
        "configuration_count": len(grid_results),
        "stage_one_builds_per_task": 1,
        "graph_builds_per_task": 1,
        "mismatches": mismatches,
    }


def compare_rankings_to_frozen_hybrid(
    observed_records: list[dict[str, Any]],
    frozen_hybrid: dict[str, Any],
) -> dict[str, Any]:
    frozen_by_id = {task["instance_id"]: task for task in frozen_hybrid["tasks"]}
    ranking_mismatches: list[str] = []
    metric_mismatches: list[str] = []
    for record in observed_records:
        frozen = frozen_by_id.get(record["instance_id"])
        if frozen is None or _retrieved_identities(record["retrieved"]) != _retrieved_identities(
            frozen["retrieved"]
        ):
            ranking_mismatches.append(record["instance_id"])
            continue
        if record["file_metrics"] != frozen["file_metrics"]:
            metric_mismatches.append(record["instance_id"])
        if record["symbol_metrics"] != frozen.get("symbol_metrics", {}):
            metric_mismatches.append(record["instance_id"])
    observed_aggregate = aggregate_evaluation_records(observed_records)
    aggregate_match = (
        observed_aggregate["file"] == frozen_hybrid["aggregate"]["file"]
        and observed_aggregate["symbol_complete"]
        == frozen_hybrid["aggregate"]["symbol_complete"]
    )
    return {
        "status": "PASS"
        if not ranking_mismatches and not metric_mismatches and aggregate_match
        else "FAIL",
        "ranking_mismatch_instance_ids": ranking_mismatches,
        "metric_mismatch_instance_ids": sorted(set(metric_mismatches)),
        "aggregate_metrics_match": aggregate_match,
    }


def build_rank_changes(
    selected: dict[str, Any],
    hybrid_reference: dict[str, Any],
) -> list[dict[str, Any]]:
    hybrid_by_id = {task["instance_id"]: task for task in hybrid_reference["tasks"]}
    rows: list[dict[str, Any]] = []
    for task in selected["tasks"]:
        hybrid = hybrid_by_id[task["instance_id"]]
        selected_rank = _best_rank(task["gold_file_ranks"])
        hybrid_rank = _best_rank(hybrid["gold_file_ranks"])
        selected_value = selected_rank if selected_rank is not None else math.inf
        hybrid_value = hybrid_rank if hybrid_rank is not None else math.inf
        if selected_value < hybrid_value:
            change = "improved"
        elif selected_value > hybrid_value:
            change = "worsened"
        else:
            change = "unchanged"
        rows.append(
            {
                "instance_id": task["instance_id"],
                "repo": task["repo"],
                "hybrid_best_gold_file_rank": hybrid_rank,
                "selected_v1_best_gold_file_rank": selected_rank,
                "file_rank_change": change,
                "hybrid_miss5_to_v1_hit5": hybrid_rank is None and selected_rank is not None,
                "hybrid_hit5_to_v1_miss5": hybrid_rank is not None and selected_rank is None,
            }
        )
    return rows


def primary_metric_delta(
    selected: dict[str, Any],
    hybrid_reference: dict[str, Any],
) -> dict[str, dict[str, float]]:
    output: dict[str, dict[str, float]] = {}
    for section in ("file", "symbol_complete"):
        selected_metrics = selected["aggregate"][section]
        hybrid_metrics = hybrid_reference["aggregate"][section]
        output[section] = {
            key: float(selected_metrics[key]) - float(hybrid_metrics[key])
            for key in selected_metrics
            if key != "task_count" and key in hybrid_metrics
        }
    return output


def compare_repeat_result(
    original: dict[str, Any],
    repeated: dict[str, Any],
) -> dict[str, Any]:
    original_tasks = {task["instance_id"]: task for task in original["tasks"]}
    repeated_tasks = {task["instance_id"]: task for task in repeated["tasks"]}
    mismatches: list[str] = []
    for instance_id, original_task in original_tasks.items():
        repeated_task = repeated_tasks.get(instance_id)
        if repeated_task is None or _retrieved_identities(
            original_task["retrieved"]
        ) != _retrieved_identities(repeated_task["retrieved"]):
            mismatches.append(instance_id)
    aggregate_match = original["aggregate"] == repeated["aggregate"]
    return {
        "status": "PASS" if not mismatches and aggregate_match else "FAIL",
        "aggregate_metrics_identical": aggregate_match,
        "ordered_top_k_identity_mismatch_instance_ids": mismatches,
    }


def build_selection_manifest(
    *,
    grid_results: list[dict[str, Any]],
    selection: dict[str, Any],
    preflight: dict[str, Any],
    stage_one_audit: dict[str, Any],
    graph_audit: dict[str, Any],
    hybrid_audit: dict[str, Any],
    reproducibility: dict[str, Any],
) -> dict[str, Any]:
    selected = next(
        result
        for result in grid_results
        if result["config_id"] == selection["selected_configuration_id"]
    )
    return {
        "phase": PHASE,
        "selection_status": "selected_by_frozen_protocol",
        "configurations": [
            {
                **result["parameters"],
                "config_id": result["config_id"],
                "grid_order": result["grid_order"],
                "selection_key_values": selection_key_values(result),
            }
            for result in grid_results
        ],
        "selected_configuration_id": selected["config_id"],
        "selected": dict(selected["parameters"]),
        "selection_key_values": dict(selection["selection_key_values"]),
        "tie_breaking_path": list(selection["tie_breaking_path"]),
        "frozen_design_sha256": preflight["design_sha256"],
        "frozen_spec_sha256": preflight["spec_sha256"],
        "phase7a_evidence_manifest_sha256": preflight[
            "phase7a_evidence_manifest_sha256"
        ],
        "phase7c1_graph_stats_sha256": preflight["phase7c1_graph_stats_sha256"],
        "pre_metric_implementation_commit": preflight["git_commit"],
        "pre_metric_implementation_tag": PRE_METRIC_TAG,
        "stage_one_audit": stage_one_audit,
        "graph_audit": graph_audit,
        "hybrid_reference_audit": hybrid_audit,
        "reproducibility": reproducibility,
        "grid_modified_after_results": False,
        "test90_accessed": False,
        "ablations_executed": False,
    }


def render_summary(
    *,
    grid_results: list[dict[str, Any]],
    selected: dict[str, Any],
    hybrid_reference: dict[str, Any],
    selection: dict[str, Any],
    rank_changes: list[dict[str, Any]],
    deltas: dict[str, dict[str, float]],
    reproducibility: dict[str, Any],
) -> str:
    headers = [
        "ID",
        "K_seed",
        "lambda_struct",
        "lambda_role",
        "FileMRR@5",
        "FileHit@5",
        "FileRecall@5",
        "SymbolMRR@5",
        "SymbolHit@5",
        "SymbolRecall@5",
    ]
    lines = [
        "# RepoContext Phase 7C.2",
        "",
        "## Frozen Grid",
        "",
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for result in grid_results:
        key = selection_key_values(result)
        parameters = result["parameters"]
        values = [
            result["config_id"],
            str(parameters["K_seed"]),
            str(parameters["lambda_struct"]),
            str(parameters["lambda_role"]),
            _format_metric(key["FileMRR@5"]),
            _format_metric(key["FileHit@5"]),
            _format_metric(key["FileRecall@5"]),
            _format_metric(key["SymbolMRR@5"]),
            _format_metric(key["SymbolHit@5"]),
            _format_metric(key["SymbolRecall@5"]),
        ]
        lines.append("| " + " | ".join(values) + " |")
    counts = {
        label: sum(row["file_rank_change"] == label for row in rank_changes)
        for label in ("improved", "unchanged", "worsened")
    }
    miss_to_hit = [row["instance_id"] for row in rank_changes if row["hybrid_miss5_to_v1_hit5"]]
    hit_to_miss = [row["instance_id"] for row in rank_changes if row["hybrid_hit5_to_v1_miss5"]]
    lines.extend(
        [
            "",
            "## Selection",
            "",
            f"Selected: **{selected['config_id']}** with `{selected['parameters']}`.",
            "Selection was performed only by the frozen lexicographic rule.",
            "",
            "## Hybrid Reference",
            "",
            f"Hybrid FileMRR@5: {_format_metric(hybrid_reference['aggregate']['file']['FileMRR@5'])}",
            f"Selected V1 FileMRR@5: {_format_metric(selected['aggregate']['file']['FileMRR@5'])}",
            f"FileMRR@5 delta: {_format_metric(deltas['file']['FileMRR@5'])}",
            "",
            "## Per-task File Rank Changes",
            "",
            f"Improved: {counts['improved']}; unchanged: {counts['unchanged']}; worsened: {counts['worsened']}.",
            f"Hybrid miss@5 to V1 hit@5: {', '.join(miss_to_hit) if miss_to_hit else 'none'}.",
            f"Hybrid hit@5 to V1 miss@5: {', '.join(hit_to_miss) if hit_to_miss else 'none'}.",
            "",
            "## Reproducibility",
            "",
            f"Status: **{reproducibility['status']}**.",
            "",
            "Test90 was not accessed. Ablations were not executed.",
        ]
    )
    return "\n".join(lines) + "\n"


def write_phase7c2_artifacts(
    *,
    output_dir: str | Path,
    grid_results: list[dict[str, Any]],
    selection_manifest: dict[str, Any],
    rank_changes: list[dict[str, Any]],
    summary: str,
    hybrid_reference: dict[str, Any],
    dense_cache_audit: dict[str, Any],
) -> dict[str, Path]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    grid_payload = {
        "phase": PHASE,
        "configuration_count": len(grid_results),
        "complete_symbol_denominator": EXPECTED_COMPLETE_SYMBOL_TASK_COUNT,
        "stage_one": {
            "method_id": "hybrid_rrf",
            "rrf_k": RRF_K,
            "source_depth": RRF_SOURCE_DEPTH,
        },
        "hybrid_reference": hybrid_reference,
        "grid_results": grid_results,
        "test90_accessed": False,
        "ablations_executed": False,
    }
    paths = {
        "grid_results": _write_json(output / "grid_results.json", grid_payload),
        "grid_results_jsonl": _write_jsonl(output / "grid_results.jsonl", grid_results),
        "selection_manifest": _write_json(
            output / "selection_manifest.json",
            selection_manifest,
        ),
        "per_task_rank_changes": _write_jsonl(
            output / "per_task_rank_changes.jsonl",
            rank_changes,
        ),
        "summary": _write_text(output / "summary.md", summary),
        "dense_cache_audit": _write_json(
            output / "dense_cache_audit.json",
            dense_cache_audit,
        ),
    }
    return paths


def _selection_metric(result: dict[str, Any], section: str, metric: str) -> float:
    return float(result["aggregate"][section][metric])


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
    record: dict[str, Any] = {
        "rank": rank,
        "file": chunk.file_path,
        "symbol": chunk.symbol,
        "chunk_type": chunk.chunk_type,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "score": float(result.score),
    }
    if result.explanation:
        record["explanation"] = result.explanation
    return record


def _gold_file_ranks(
    results: list[RetrievalResult],
    gold_files: Iterable[str],
) -> list[dict[str, Any]]:
    rank_by_file: dict[str, int] = {}
    for rank, result in enumerate(results, start=1):
        rank_by_file.setdefault(normalize_repo_path(result.chunk.file_path), rank)
    return [
        {"file": path, "rank": rank_by_file.get(path)}
        for path in (normalize_repo_path(value) for value in gold_files)
    ]


def _gold_symbol_ranks(
    results: list[RetrievalResult],
    gold_symbols: Iterable[Any],
) -> list[dict[str, Any]]:
    rank_by_identity = {
        (
            normalize_repo_path(result.chunk.file_path),
            result.chunk.symbol,
            result.chunk.chunk_type,
        ): rank
        for rank, result in enumerate(results, start=1)
    }
    return [
        {
            "file": symbol.file,
            "symbol": symbol.symbol,
            "symbol_type": symbol.symbol_type,
            "rank": rank_by_identity.get((symbol.file, symbol.symbol, symbol.symbol_type)),
        }
        for symbol in gold_symbols
    ]


def _best_rank(records: list[dict[str, Any]]) -> int | None:
    ranks = [int(record["rank"]) for record in records if record.get("rank") is not None]
    return min(ranks) if ranks else None


def _retrieved_identities(records: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            normalize_repo_path(record["file"]),
            record.get("symbol", ""),
            record["chunk_type"],
            int(record["start_line"]),
            int(record["end_line"]),
        )
        for record in records
    ]


def _format_metric(value: float) -> str:
    return f"{float(value):.6f}"


def _write_json(path: Path, payload: Any) -> Path:
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path


def _write_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> Path:
    path.write_text(
        "".join(
            json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n"
            for record in records
        ),
        encoding="utf-8",
    )
    return path


def _write_text(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _git_output(arguments: list[str]) -> str:
    completed = subprocess.run(
        ["git", *arguments],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()
