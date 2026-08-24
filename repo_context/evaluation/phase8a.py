from __future__ import annotations

import hashlib
import json
import platform
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

import numpy as np

from repo_context.dataset.repository import prepare_repository
from repo_context.dataset.schema import normalize_repo_path
from repo_context.dense import (
    DENSE_DOCUMENT_REPRESENTATION,
    DENSE_DOCUMENT_REPRESENTATION_VERSION,
    DENSE_MODEL_ID,
    DENSE_NORMALIZE_EMBEDDINGS,
    DenseEmbeddingCache,
    _document_fingerprint,
    _identity_as_list,
)
from repo_context.evaluation.metrics import candidate_fingerprint
from repo_context.evaluation.phase7c4 import (
    DEFAULT_INPUT_PATHS,
    EXPECTED_TEST_PATH,
    FROZEN_EVIDENCE_SHA256,
    verify_frozen_evidence,
)
from repo_context.index import RepoIndex
from repo_context.retrievers import candidate_identity
from repo_context.structure_graph import (
    FORMAL_CHUNK_TYPES,
    STRUCTURAL_RELATIONS,
    build_structure_graph,
    graph_signature_sha256,
)

PHASE = "8A"
CAMPAIGN = "locked_test90_final_evaluation"
FINAL_GIT_COMMIT = "292a2cd88181acfcb233773f74279390a1a75625"
FINAL_GIT_TAG = "repocontext-v1-final"
FINAL_METHOD_FINGERPRINT = (
    "848a40d4cb1f89a97e4f176245fc39f32c7955ee8ad56e35b5961422035f34b8"
)
EXPECTED_TEST_TASK_COUNT = 90
EXPECTED_DENSE_REVISION = "3c4b60807d71f79b43f3c4363786d9493691f8b1"
EXPECTED_DENSE_MAX_SEQ_LENGTH = 8192
EXPECTED_EMBEDDING_DIMENSION = 768
EXPECTED_EMBEDDING_DTYPE_BYTES = 4
TINY_RECONCILIATION_ROW_LIMIT = 10

PERFORMANCE_KEY_MARKERS = (
    "gold",
    "retrieved",
    "ranking",
    "filehit",
    "symbolhit",
    "recall@",
    "mrr",
    "metric",
)
ALLOWED_GUARD_KEYS = {
    "dense_ranking_computed",
    "gold_intersection_computed",
    "retrieval_ranking_executed",
    "test90_metrics_computed",
    "test90_gold_ranks_computed",
}


@dataclass(frozen=True)
class ReadinessTask:
    instance_id: str
    repo: str
    base_commit: str


@dataclass(frozen=True)
class FreezeVerification:
    commit: str
    tags_at_head: tuple[str, ...]
    fingerprint: str
    frozen_evidence: dict[str, dict[str, str]]
    evaluation_commit: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "PASS",
            "current_commit": self.evaluation_commit or self.commit,
            "final_method_commit": self.commit,
            "tags_at_head": list(self.tags_at_head),
            "final_method_fingerprint": self.fingerprint,
            "frozen_evidence": self.frozen_evidence,
        }


def verify_final_freeze(
    *,
    method_manifest_path: str | Path = (
        "data/phase7c4/repocontext_v1_final_manifest.json"
    ),
    phase8_lock_path: str | Path = "data/phase7c4/phase8_protocol_lock.json",
    frozen_input_paths: Mapping[str, str | Path] = DEFAULT_INPUT_PATHS,
) -> FreezeVerification:
    evaluation_commit = _git_output(("rev-parse", "HEAD"))
    commit = _git_output(("rev-parse", f"{FINAL_GIT_TAG}^{{commit}}"))
    tags = tuple(_git_output(("tag", "--points-at", commit)).splitlines())
    if not _git_is_ancestor(commit, evaluation_commit):
        raise ValueError(
            "Final method freeze verification failed: current evaluation commit "
            "is not a descendant of repocontext-v1-final."
        )
    method_manifest = _read_json(method_manifest_path)
    phase8_lock = _read_json(phase8_lock_path)
    fingerprint = method_manifest.get("repocontext_v1_method_fingerprint_sha256")
    validate_final_freeze_values(
        commit=commit,
        tags=tags,
        fingerprint=fingerprint,
        method_manifest=method_manifest,
        phase8_lock=phase8_lock,
    )
    evidence = verify_frozen_evidence(frozen_input_paths)
    observed_hashes = {key: item["sha256"] for key, item in evidence.items()}
    if observed_hashes != FROZEN_EVIDENCE_SHA256:
        raise ValueError("Frozen evidence chain differs from Phase 7C.4.")
    return FreezeVerification(
        commit,
        tags,
        fingerprint,
        evidence,
        evaluation_commit=evaluation_commit,
    )


def validate_final_freeze_values(
    *,
    commit: str,
    tags: Iterable[str],
    fingerprint: str | None,
    method_manifest: Mapping[str, Any],
    phase8_lock: Mapping[str, Any],
) -> None:
    checks = {
        "commit": (FINAL_GIT_COMMIT, commit),
        "tag": (True, FINAL_GIT_TAG in set(tags)),
        "fingerprint": (FINAL_METHOD_FINGERPRINT, fingerprint),
        "method_status": (
            "repocontext_v1_final_method_frozen",
            method_manifest.get("status"),
        ),
        "method_test90_accessed": (False, method_manifest.get("test90_accessed")),
        "phase8_lock_status": (
            "locked_before_test_evaluation",
            phase8_lock.get("status"),
        ),
        "phase8_lock_path": (
            EXPECTED_TEST_PATH,
            phase8_lock.get("test_input", {}).get("path"),
        ),
        "phase8_lock_count": (
            EXPECTED_TEST_TASK_COUNT,
            phase8_lock.get("test_input", {}).get("expected_task_count"),
        ),
        "phase8_lock_fingerprint": (
            FINAL_METHOD_FINGERPRINT,
            phase8_lock.get("final_method", {}).get(
                "repocontext_v1_method_fingerprint_sha256"
            ),
        ),
        "phase8_test_tuning": (False, phase8_lock.get("test_results_used_for_tuning")),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    if mismatches:
        raise ValueError(f"Final method freeze verification failed: {mismatches}")


def load_test90_execution_tasks(path: str | Path) -> list[ReadinessTask]:
    normalized = Path(path).as_posix().lower()
    if not normalized.endswith(EXPECTED_TEST_PATH.lower()):
        raise ValueError(f"Phase 8A accepts only locked Test90 at {EXPECTED_TEST_PATH}.")
    tasks = _load_execution_projection(path)
    if len(tasks) != EXPECTED_TEST_TASK_COUNT:
        raise ValueError(
            f"Phase 8A requires exactly 90 Test tasks, got {len(tasks)}."
        )
    ids = [task.instance_id for task in tasks]
    if len(set(ids)) != len(ids):
        raise ValueError("Test90 contains duplicate instance IDs.")
    return tasks


def load_repository_projection(path: str | Path) -> list[str]:
    repos: list[str] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            repo = str(row.get("repo", "")).strip()
            if not repo:
                raise ValueError(f"Missing repo at line {line_number} in {path}.")
            repos.append(repo)
    return repos


def build_membership_audit(
    test_tasks: Iterable[ReadinessTask],
    dev_repositories: Iterable[str],
) -> dict[str, Any]:
    tasks = list(test_tasks)
    distribution = Counter(task.repo for task in tasks)
    intersection = sorted(set(distribution).intersection(dev_repositories))
    return {
        "test_task_count": len(tasks),
        "test_repository_count": len(distribution),
        "test_repository_distribution": dict(sorted(distribution.items())),
        "dev_test_repository_intersection": intersection,
        "repo_disjoint": not intersection,
    }


def dense_cache_metadata(index: RepoIndex, fingerprint: str) -> dict[str, Any]:
    ordered = sorted(index.chunks, key=candidate_identity)
    documents = [chunk.text for chunk in ordered]
    return {
        "model_id": DENSE_MODEL_ID,
        "model_revision": EXPECTED_DENSE_REVISION,
        "candidate_fingerprint": fingerprint,
        "candidate_count": len(ordered),
        "candidate_identities": [_identity_as_list(chunk) for chunk in ordered],
        "document_fingerprint": _document_fingerprint(documents),
        "document_representation": DENSE_DOCUMENT_REPRESENTATION,
        "document_representation_version": DENSE_DOCUMENT_REPRESENTATION_VERSION,
        "max_seq_length": EXPECTED_DENSE_MAX_SEQ_LENGTH,
        "normalize_embeddings": DENSE_NORMALIZE_EMBEDDINGS,
    }


def load_cache_catalog(cache_dir: str | Path) -> list[tuple[Path, dict[str, Any]]]:
    records: list[tuple[Path, dict[str, Any]]] = []
    root = Path(cache_dir)
    if not root.is_dir():
        return records
    for metadata_path in sorted(root.glob("*/metadata.json")):
        try:
            metadata = _read_json(metadata_path)
        except (OSError, json.JSONDecodeError):
            continue
        records.append((metadata_path.parent, metadata))
    return records


def audit_dense_cache_entry(
    task: ReadinessTask,
    index: RepoIndex,
    fingerprint: str,
    *,
    cache_dir: str | Path,
    cache_catalog: Iterable[tuple[Path, dict[str, Any]]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    expected = dense_cache_metadata(index, fingerprint)
    paths = DenseEmbeddingCache(cache_dir).paths_for(expected)
    metadata_exists = paths.metadata_path.is_file()
    embeddings_exists = paths.embeddings_path.is_file()
    cache_available = metadata_exists and embeddings_exists
    cache_valid = False
    fingerprint_mismatch = False
    invalid_reason: str | None = None
    observed_metadata: dict[str, Any] | None = None

    if metadata_exists:
        try:
            observed_metadata = _read_json(paths.metadata_path)
        except (OSError, json.JSONDecodeError):
            invalid_reason = "metadata_unreadable"
    if observed_metadata is not None:
        fingerprint_mismatch = (
            observed_metadata.get("candidate_fingerprint") != fingerprint
        )
        if observed_metadata != expected:
            invalid_reason = "metadata_mismatch"
    if cache_available and observed_metadata == expected:
        try:
            embeddings = np.load(paths.embeddings_path, mmap_mode="r")
            if embeddings.shape != (
                expected["candidate_count"],
                EXPECTED_EMBEDDING_DIMENSION,
            ):
                invalid_reason = "embedding_shape_mismatch"
            elif embeddings.dtype != np.float32:
                invalid_reason = "embedding_dtype_mismatch"
            else:
                cache_valid = True
            del embeddings
        except (OSError, ValueError):
            invalid_reason = "embeddings_unreadable"

    if cache_valid:
        classification = {
            "instance_id": task.instance_id,
            "repo": task.repo,
            "classification": "VALID_EXACT_CACHE",
            "source_cache_path": paths.path.as_posix(),
            "source_candidate_fingerprint": fingerprint,
            "current_candidate_fingerprint": fingerprint,
            "changed_candidate_identities": {"source_only": [], "current_only": []},
            "audited_symlink_fallback_shape": False,
            "rows_reusable_from_compatible_cache": expected["candidate_count"],
            "rows_requiring_new_encoding": 0,
        }
    else:
        classification = classify_cache_miss(
            task,
            expected,
            paths.path,
            cache_catalog,
            exact_cache_invalid=(cache_available and invalid_reason is not None),
            invalid_reason=invalid_reason,
        )

    record = {
        "instance_id": task.instance_id,
        "repo": task.repo,
        "candidate_count": expected["candidate_count"],
        "candidate_fingerprint": fingerprint,
        "model_id": DENSE_MODEL_ID,
        "model_revision": EXPECTED_DENSE_REVISION,
        "document_representation": DENSE_DOCUMENT_REPRESENTATION,
        "document_representation_version": DENSE_DOCUMENT_REPRESENTATION_VERSION,
        "max_seq_length": EXPECTED_DENSE_MAX_SEQ_LENGTH,
        "normalize_embeddings": DENSE_NORMALIZE_EMBEDDINGS,
        "cache_path": paths.path.as_posix(),
        "cache_available": cache_available,
        "cache_valid": cache_valid,
        "fingerprint_mismatch": fingerprint_mismatch,
        "invalid_reason": invalid_reason,
        "miss_classification": classification["classification"],
    }
    assert_no_performance_fields(record)
    return record, classification


def classify_cache_miss(
    task: ReadinessTask,
    expected: Mapping[str, Any],
    target_cache_path: Path,
    cache_catalog: Iterable[tuple[Path, dict[str, Any]]],
    *,
    exact_cache_invalid: bool,
    invalid_reason: str | None,
) -> dict[str, Any]:
    current_identities = [tuple(item) for item in expected["candidate_identities"]]
    current_set = set(current_identities)
    compatible_symlink: list[tuple[int, Path, dict[str, Any], list[Any], list[Any]]] = []
    for source_path, metadata in cache_catalog:
        if source_path == target_cache_path or not _same_dense_configuration(metadata):
            continue
        source_values = metadata.get("candidate_identities")
        if not isinstance(source_values, list):
            continue
        source_identities = [tuple(item) for item in source_values]
        source_set = set(source_identities)
        source_only = sorted(source_set - current_set)
        current_only = sorted(current_set - source_set)
        if _is_audited_symlink_fallback_shape(source_only, current_only):
            compatible_symlink.append(
                (
                    len(source_set & current_set),
                    source_path,
                    metadata,
                    source_only,
                    current_only,
                )
            )

    if compatible_symlink:
        _, source_path, metadata, source_only, current_only = max(
            compatible_symlink,
            key=lambda item: (item[0], item[1].as_posix()),
        )
        return {
            "instance_id": task.instance_id,
            "repo": task.repo,
            "classification": "B_AUDITED_CROSS_PLATFORM_SYMLINK_MISMATCH",
            "source_cache_path": source_path.as_posix(),
            "source_candidate_fingerprint": metadata.get("candidate_fingerprint"),
            "current_candidate_fingerprint": expected["candidate_fingerprint"],
            "changed_candidate_identities": {
                "source_only": [list(item) for item in source_only],
                "current_only": [list(item) for item in current_only],
            },
            "audited_symlink_fallback_shape": True,
            "rows_reusable_from_compatible_cache": len(current_set - set(current_only)),
            "rows_requiring_new_encoding": len(current_only),
        }

    classification = (
        "C_UNEXPLAINED_FINGERPRINT_OR_CACHE_MISMATCH"
        if exact_cache_invalid
        else "A_ORDINARY_MISSING_CACHE"
    )
    return {
        "instance_id": task.instance_id,
        "repo": task.repo,
        "classification": classification,
        "source_cache_path": target_cache_path.as_posix() if exact_cache_invalid else None,
        "source_candidate_fingerprint": None,
        "current_candidate_fingerprint": expected["candidate_fingerprint"],
        "changed_candidate_identities": {"source_only": [], "current_only": []},
        "audited_symlink_fallback_shape": False,
        "invalid_reason": invalid_reason,
        "rows_reusable_from_compatible_cache": 0,
        "rows_requiring_new_encoding": expected["candidate_count"],
    }


def summarize_dense_cache(
    records: list[dict[str, Any]],
    classifications: list[dict[str, Any]],
) -> dict[str, Any]:
    classification_counts = Counter(item["classification"] for item in classifications)
    summary = {
        "phase": PHASE,
        "frozen_dense_configuration": {
            "model_id": DENSE_MODEL_ID,
            "revision": EXPECTED_DENSE_REVISION,
            "document_representation": DENSE_DOCUMENT_REPRESENTATION,
            "document_representation_version": DENSE_DOCUMENT_REPRESENTATION_VERSION,
            "max_seq_length": EXPECTED_DENSE_MAX_SEQ_LENGTH,
            "normalize_embeddings": DENSE_NORMALIZE_EMBEDDINGS,
            "embedding_dimension": EXPECTED_EMBEDDING_DIMENSION,
            "dtype": "float32",
        },
        "task_count": len(records),
        "available_cache_count": sum(item["cache_available"] for item in records),
        "valid_cache_count": sum(item["cache_valid"] for item in records),
        "missing_cache_count": sum(not item["cache_available"] for item in records),
        "invalid_cache_count": sum(
            item["cache_available"] and not item["cache_valid"] for item in records
        ),
        "fingerprint_mismatch_count": sum(item["fingerprint_mismatch"] for item in records),
        "fingerprint_mismatch_instance_ids": [
            item["instance_id"] for item in records if item["fingerprint_mismatch"]
        ],
        "classification_counts": dict(sorted(classification_counts.items())),
        "records": records,
        "query_embeddings_computed": False,
        "dense_ranking_computed": False,
    }
    assert_no_performance_fields(summary, allowed_guard_keys=ALLOWED_GUARD_KEYS)
    return summary


def build_gpu_workload_estimate(
    classifications: list[dict[str, Any]],
    candidate_inventory: list[dict[str, Any]],
    *,
    cuda_available: bool,
) -> dict[str, Any]:
    misses = [item for item in classifications if item["rows_requiring_new_encoding"] > 0]
    reusable_rows = sum(item["rows_reusable_from_compatible_cache"] for item in misses)
    rows_to_encode = sum(item["rows_requiring_new_encoding"] for item in misses)
    per_repo: dict[str, dict[str, int]] = defaultdict(
        lambda: {"missing_task_count": 0, "rows_reusable": 0, "rows_to_encode": 0}
    )
    for item in misses:
        values = per_repo[item["repo"]]
        values["missing_task_count"] += 1
        values["rows_reusable"] += item["rows_reusable_from_compatible_cache"]
        values["rows_to_encode"] += item["rows_requiring_new_encoding"]

    text_lengths = [
        length
        for item in candidate_inventory
        for length in item.get("candidate_text_lengths_chars", [])
    ]
    return {
        "phase": PHASE,
        "missing_task_count": len(misses),
        "total_missing_candidate_rows": sum(
            item["candidate_count"]
            for item in candidate_inventory
            if item["instance_id"] in {miss["instance_id"] for miss in misses}
        ),
        "rows_reusable_from_compatible_frozen_cache": reusable_rows,
        "rows_requiring_new_encoding": rows_to_encode,
        "embedding_dimension": EXPECTED_EMBEDDING_DIMENSION,
        "embedding_dtype": "float32",
        "raw_embedding_bytes": (
            rows_to_encode
            * EXPECTED_EMBEDDING_DIMENSION
            * EXPECTED_EMBEDDING_DTYPE_BYTES
        ),
        "raw_embedding_gib": (
            rows_to_encode
            * EXPECTED_EMBEDDING_DIMENSION
            * EXPECTED_EMBEDDING_DTYPE_BYTES
            / (1024**3)
        ),
        "per_repository": dict(sorted(per_repo.items())),
        "candidate_text_length_chars": descriptive_statistics(text_lengths),
        "token_count_available_without_model_loading": False,
        "token_truncation_risk": "not quantified without loading the frozen tokenizer",
        "cuda_available": cuda_available,
        "encoding_performed": False,
        "wall_clock_duration_estimated": False,
    }


def determine_readiness_status(
    *,
    test_task_count: int,
    checkout_ready_count: int,
    graph_ready_count: int,
    formal_structure_loss_count: int,
    dense_valid_count: int,
    classifications: Iterable[Mapping[str, Any]],
    rows_to_encode: int,
    cuda_available: bool,
) -> tuple[str, list[str]]:
    reasons: list[str] = []
    values = list(classifications)
    unexplained = [
        item["instance_id"]
        for item in values
        if item.get("classification") == "C_UNEXPLAINED_FINGERPRINT_OR_CACHE_MISMATCH"
    ]
    symlink_rows = sum(
        int(item.get("rows_requiring_new_encoding", 0))
        for item in values
        if item.get("classification") == "B_AUDITED_CROSS_PLATFORM_SYMLINK_MISMATCH"
    )
    non_symlink_rows = rows_to_encode - symlink_rows
    if test_task_count != EXPECTED_TEST_TASK_COUNT:
        reasons.append("test_task_count_not_90")
    if checkout_ready_count != EXPECTED_TEST_TASK_COUNT:
        reasons.append("base_checkout_or_index_not_ready_for_all_tasks")
    if graph_ready_count != EXPECTED_TEST_TASK_COUNT:
        reasons.append("graph_not_ready_for_all_tasks")
    if formal_structure_loss_count:
        reasons.append("formal_structural_candidate_loss")
    if unexplained:
        reasons.append("unexplained_candidate_fingerprint_or_cache_mismatch")
    if reasons:
        return "BLOCKED", reasons
    if dense_valid_count == EXPECTED_TEST_TASK_COUNT:
        return "READY_FOR_PHASE_8B", []
    if symlink_rows and not non_symlink_rows and symlink_rows <= TINY_RECONCILIATION_ROW_LIMIT:
        return "BLOCKED", ["tiny_audited_symlink_reconciliation_requires_human_review"]
    if rows_to_encode:
        reason = "substantial_dense_cache_materialization_requires_gpu"
        if cuda_available:
            reason += "_cuda_available_but_phase8a_did_not_encode"
        return "GPU_REQUIRED", [reason]
    return "BLOCKED", ["dense_cache_not_ready_for_unclassified_reason"]


def build_readiness_manifest(
    *,
    freeze: FreezeVerification,
    membership: Mapping[str, Any],
    candidate_summary: Mapping[str, Any],
    graph_summary: Mapping[str, Any],
    parse_summary: Mapping[str, Any],
    dense_summary: Mapping[str, Any],
    workload: Mapping[str, Any],
    checkout_failures: list[dict[str, Any]],
    status: str,
    status_reasons: list[str],
) -> dict[str, Any]:
    manifest = {
        "phase": PHASE,
        "campaign": CAMPAIGN,
        "final_git_commit": FINAL_GIT_COMMIT,
        "final_git_tag": FINAL_GIT_TAG,
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "freeze_verification": freeze.to_dict(),
        "environment": {
            "python_version": sys.version,
            "platform": platform.platform(),
        },
        "membership_audit": dict(membership),
        "test_task_count": membership["test_task_count"],
        "test90_accessed": True,
        "test90_metrics_computed": False,
        "test90_gold_ranks_computed": False,
        "test90_results_used_for_tuning": False,
        "method_modified_after_freeze": False,
        "checkout_ready_count": candidate_summary["ready_task_count"],
        "checkout_failures": checkout_failures,
        "candidate_total": candidate_summary["candidate_total"],
        "candidate_summary": dict(candidate_summary),
        "graph_ready_count": graph_summary["graph_ready_count"],
        "graph_summary": dict(graph_summary),
        "structural_parse_coverage": dict(parse_summary),
        "formal_structure_loss_count": parse_summary[
            "formal_candidate_structural_loss_count"
        ],
        "dense_cache_valid_count": dense_summary["valid_cache_count"],
        "dense_cache_missing_count": dense_summary["missing_cache_count"],
        "dense_cache_invalid_count": dense_summary["invalid_cache_count"],
        "gpu_workload": {
            "rows_requiring_new_encoding": workload["rows_requiring_new_encoding"],
            "raw_embedding_bytes": workload["raw_embedding_bytes"],
            "cuda_available": workload["cuda_available"],
        },
        "retrieval_ranking_executed": False,
        "query_embeddings_computed": False,
        "ablation_executed": False,
        "status": status,
        "status_reasons": status_reasons,
    }
    validate_readiness_manifest(manifest)
    return manifest


def validate_readiness_manifest(manifest: Mapping[str, Any]) -> None:
    if manifest.get("final_git_commit") != FINAL_GIT_COMMIT:
        raise ValueError("Phase 8A manifest commit differs from final freeze.")
    if manifest.get("final_git_tag") != FINAL_GIT_TAG:
        raise ValueError("Phase 8A manifest tag differs from final freeze.")
    if manifest.get("final_method_fingerprint") != FINAL_METHOD_FINGERPRINT:
        raise ValueError("Phase 8A manifest method fingerprint differs from final freeze.")
    required_flags = {
        "test90_accessed": True,
        "test90_metrics_computed": False,
        "test90_gold_ranks_computed": False,
        "test90_results_used_for_tuning": False,
        "method_modified_after_freeze": False,
        "retrieval_ranking_executed": False,
        "query_embeddings_computed": False,
        "ablation_executed": False,
    }
    mismatches = {
        key: {"expected": expected, "observed": manifest.get(key)}
        for key, expected in required_flags.items()
        if manifest.get(key) is not expected
    }
    if mismatches:
        raise ValueError(f"Invalid Phase 8A access/performance flags: {mismatches}")
    assert_no_performance_fields(manifest, allowed_guard_keys=ALLOWED_GUARD_KEYS)


def build_candidate_summary(inventory: list[dict[str, Any]]) -> dict[str, Any]:
    ready = [item for item in inventory if item.get("index_ready")]
    counts = [int(item["candidate_count"]) for item in ready]
    by_repo: dict[str, list[int]] = defaultdict(list)
    for item in ready:
        by_repo[item["repo"]].append(int(item["candidate_count"]))
    return {
        "task_count": len(inventory),
        "ready_task_count": len(ready),
        "candidate_total": sum(counts),
        "candidate_count": descriptive_statistics(counts),
        "by_repository": {
            repo: {
                "task_count": len(values),
                "mean_candidate_count": statistics.fmean(values),
                "max_candidate_count": max(values),
                "total_candidate_count": sum(values),
            }
            for repo, values in sorted(by_repo.items())
        },
        "deterministic_repeat_checked_instance_ids": [
            item["instance_id"]
            for item in inventory
            if item.get("deterministic_repeat_checked")
        ],
        "deterministic_repeat_mismatch_instance_ids": [
            item["instance_id"]
            for item in inventory
            if item.get("deterministic_repeat_checked")
            and not item.get("deterministic_repeat_match")
        ],
    }


def build_graph_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ready = [item for item in rows if item.get("graph_ready")]
    return {
        "task_count": len(rows),
        "graph_ready_count": len(ready),
        "graph_failure_instance_ids": [
            item["instance_id"] for item in rows if not item.get("graph_ready")
        ],
        "edge_count_totals": {
            relation: sum(item["edge_counts"][relation] for item in ready)
            for relation in STRUCTURAL_RELATIONS
        },
        "invalid_edge_count": sum(item["invalid_edge_count"] for item in ready),
        "self_loop_count": sum(item["self_loop_count"] for item in ready),
        "reverse_call_exact_inverse_all": all(
            item["reverse_call_exact_inverse"] for item in ready
        ),
        "deterministic_repeat_checked_instance_ids": [
            item["instance_id"]
            for item in ready
            if item.get("deterministic_repeat_checked")
        ],
        "deterministic_repeat_mismatch_instance_ids": [
            item["instance_id"]
            for item in ready
            if item.get("deterministic_repeat_checked")
            and not item.get("deterministic_repeat_match")
        ],
    }


def build_parse_summary(
    parse_records: list[dict[str, Any]],
    *,
    total_candidates: int,
    total_formal_candidates: int,
) -> dict[str, Any]:
    failed_candidates = sum(item["candidate_count_in_file"] for item in parse_records)
    failed_formal = sum(item["formal_candidate_count"] for item in parse_records)
    affected = sorted({item["instance_id"] for item in parse_records})
    return {
        "parse_failure_occurrences": len(parse_records),
        "affected_task_count": len(affected),
        "affected_instance_ids": affected,
        "formal_candidate_structural_loss_count": failed_formal,
        "candidate_weighted_structural_parse_coverage": _coverage(
            total_candidates, failed_candidates
        ),
        "formal_candidate_structural_parse_coverage": _coverage(
            total_formal_candidates, failed_formal
        ),
        "failed_file_candidate_count": failed_candidates,
        "total_candidate_count": total_candidates,
        "total_formal_candidate_count": total_formal_candidates,
        "gold_intersection_computed": False,
        "block_phase8b": failed_formal > 0,
    }


def parse_failure_records(
    task: ReadinessTask,
    index: RepoIndex,
    graph: Any,
) -> list[dict[str, Any]]:
    chunks_by_file: dict[str, list[Any]] = defaultdict(list)
    for chunk in index.chunks:
        chunks_by_file[normalize_repo_path(chunk.file_path)].append(chunk)
    records = []
    for failure in graph.parse_failures:
        file_path = normalize_repo_path(failure.file_path)
        chunks = chunks_by_file.get(file_path, [])
        formal_count = sum(
            chunk.chunk_type in FORMAL_CHUNK_TYPES for chunk in chunks
        )
        records.append(
            {
                "instance_id": task.instance_id,
                "repo": task.repo,
                "file_path": file_path,
                "candidate_count_in_file": len(chunks),
                "formal_candidate_count": formal_count,
                "candidate_shape_impact": (
                    "FORMAL_STRUCTURE_LOSS"
                    if formal_count
                    else "NO_FORMAL_STRUCTURE_LOSS"
                ),
                "exception_type": failure.exception_type,
                "reason_category": failure.reason_category,
            }
        )
    return records


def descriptive_statistics(values: Iterable[int]) -> dict[str, float | int | None]:
    ordered = sorted(int(value) for value in values)
    if not ordered:
        return {"count": 0, "mean": None, "median": None, "p95": None, "min": None, "max": None}
    return {
        "count": len(ordered),
        "mean": statistics.fmean(ordered),
        "median": statistics.median(ordered),
        "p95": _percentile(ordered, 0.95),
        "min": ordered[0],
        "max": ordered[-1],
    }


def assert_no_performance_fields(
    payload: Any,
    *,
    allowed_guard_keys: Iterable[str] = (),
) -> None:
    allowed = set(allowed_guard_keys)
    violations: list[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, Mapping):
            for key, item in value.items():
                key_text = str(key)
                lowered = key_text.lower()
                current = f"{path}.{key_text}" if path else key_text
                if key_text not in allowed and any(
                    marker in lowered for marker in PERFORMANCE_KEY_MARKERS
                ):
                    violations.append(current)
                walk(item, current)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{path}[{index}]")

    walk(payload, "")
    if violations:
        raise ValueError(f"Phase 8A artifact contains performance/Gold fields: {violations[:10]}")


def cuda_is_available() -> bool:
    try:
        import torch
    except ImportError:
        return False
    return bool(torch.cuda.is_available())


def write_phase8a_artifacts(
    output_dir: str | Path,
    *,
    manifest: Mapping[str, Any],
    candidate_inventory: list[dict[str, Any]],
    graph_readiness: list[dict[str, Any]],
    dense_cache_audit: Mapping[str, Any],
    cache_miss_classification: Mapping[str, Any],
    gpu_workload_estimate: Mapping[str, Any],
) -> dict[str, Path]:
    validate_readiness_manifest(manifest)
    assert_no_performance_fields(candidate_inventory)
    assert_no_performance_fields(graph_readiness)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    artifacts = {
        "readiness_manifest": _write_json(output / "readiness_manifest.json", manifest),
        "test90_candidate_inventory": _write_jsonl(
            output / "test90_candidate_inventory.jsonl",
            [_inventory_artifact_row(item) for item in candidate_inventory],
        ),
        "test90_graph_readiness": _write_jsonl(
            output / "test90_graph_readiness.jsonl", graph_readiness
        ),
        "dense_cache_audit": _write_json(
            output / "dense_cache_audit.json", dense_cache_audit
        ),
        "cache_miss_classification": _write_json(
            output / "cache_miss_classification.json", cache_miss_classification
        ),
        "gpu_workload_estimate": _write_json(
            output / "gpu_workload_estimate.json", gpu_workload_estimate
        ),
        "summary": _write_text(output / "summary.md", render_summary(
            manifest,
            dense_cache_audit,
            cache_miss_classification,
            gpu_workload_estimate,
        )),
    }
    return artifacts


def render_summary(
    manifest: Mapping[str, Any],
    dense: Mapping[str, Any],
    classifications: Mapping[str, Any],
    workload: Mapping[str, Any],
) -> str:
    membership = manifest["membership_audit"]
    candidate = manifest["candidate_summary"]
    graph = manifest["graph_summary"]
    parse = manifest["structural_parse_coverage"]
    lines = [
        "# Phase 8A Locked Test90 Readiness",
        "",
        "This is execution-readiness metadata only. No Test retrieval performance was computed.",
        "",
        f"- Status: **{manifest['status']}**",
        f"- Test tasks: {manifest['test_task_count']}",
        f"- Test repositories: {membership['test_repository_count']}",
        f"- Dev/Test repository intersection: {membership['dev_test_repository_intersection']}",
        f"- Checkout/index ready: {manifest['checkout_ready_count']}/90",
        f"- Candidate rows: {manifest['candidate_total']}",
        f"- Candidate mean/median/p95/max: {candidate['candidate_count']['mean']:.2f} / "
        f"{candidate['candidate_count']['median']} / {candidate['candidate_count']['p95']:.2f} / "
        f"{candidate['candidate_count']['max']}",
        f"- Graph ready: {manifest['graph_ready_count']}/90",
        f"- Graph invalid edges/self loops: {graph['invalid_edge_count']} / {graph['self_loop_count']}",
        f"- Parse failures / affected tasks: {parse['parse_failure_occurrences']} / {parse['affected_task_count']}",
        f"- Formal structural loss: {parse['formal_candidate_structural_loss_count']}",
        f"- Dense cache valid: {dense['valid_cache_count']}/90",
        f"- Dense cache missing/invalid: {dense['missing_cache_count']} / {dense['invalid_cache_count']}",
        f"- Cache miss classes: {classifications['classification_counts']}",
        f"- Rows requiring GPU encoding: {workload['rows_requiring_new_encoding']}",
        f"- Approximate raw embedding GiB: {workload['raw_embedding_gib']:.3f}",
        f"- CUDA available: {workload['cuda_available']}",
        "",
        "## Access Semantics",
        "",
        "- `test90_accessed = true`",
        "- `test90_metrics_computed = false`",
        "- `test90_gold_ranks_computed = false`",
        "- `test90_results_used_for_tuning = false`",
        "- `method_modified_after_freeze = false`",
        "- `retrieval_ranking_executed = false`",
        "- `query_embeddings_computed = false`",
        "",
    ]
    return "\n".join(lines)


def _inventory_artifact_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items() if key != "candidate_text_lengths_chars"}


def _load_execution_projection(path: str | Path) -> list[ReadinessTask]:
    tasks: list[ReadinessTask] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            values = {
                key: str(row.get(key, "")).strip()
                for key in ("instance_id", "repo", "base_commit")
            }
            if not all(values.values()):
                raise ValueError(
                    f"Missing execution field at line {line_number} in {path}."
                )
            tasks.append(ReadinessTask(**values))
    return tasks


def _same_dense_configuration(metadata: Mapping[str, Any]) -> bool:
    return all(
        metadata.get(key) == expected
        for key, expected in (
            ("model_id", DENSE_MODEL_ID),
            ("model_revision", EXPECTED_DENSE_REVISION),
            ("document_representation", DENSE_DOCUMENT_REPRESENTATION),
            ("document_representation_version", DENSE_DOCUMENT_REPRESENTATION_VERSION),
            ("max_seq_length", EXPECTED_DENSE_MAX_SEQ_LENGTH),
            ("normalize_embeddings", DENSE_NORMALIZE_EMBEDDINGS),
        )
    )


def _is_audited_symlink_fallback_shape(
    source_only: list[tuple[Any, ...]],
    current_only: list[tuple[Any, ...]],
) -> bool:
    if not source_only or not current_only:
        return False
    source_paths = {normalize_repo_path(str(item[0])) for item in source_only}
    current_paths = {normalize_repo_path(str(item[0])) for item in current_only}
    return (
        source_paths == current_paths
        and all("/symlink/" in f"/{path}" for path in current_paths)
        and all(str(item[2]) == "file" for item in current_only)
    )


def _coverage(total: int, lost: int) -> float | None:
    return (total - lost) / total if total else None


def _percentile(values: list[int], percentile: float) -> float:
    if len(values) == 1:
        return float(values[0])
    position = (len(values) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    fraction = position - lower
    return values[lower] + (values[upper] - values[lower]) * fraction


def _git_output(args: tuple[str, ...]) -> str:
    result = subprocess.run(
        ["git", *args],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout.strip()


def _git_is_ancestor(ancestor: str, descendant: str) -> bool:
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        check=False,
        capture_output=True,
    )
    return result.returncode == 0


def _read_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Mapping[str, Any]) -> Path:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> Path:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def _write_text(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8", newline="\n")
    return path
