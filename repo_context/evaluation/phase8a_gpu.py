from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from repo_context.dense import (
    DENSE_DOCUMENT_REPRESENTATION,
    DENSE_DOCUMENT_REPRESENTATION_VERSION,
    DENSE_MODEL_ID,
    DENSE_NORMALIZE_EMBEDDINGS,
    DenseEmbeddingCache,
    EmbeddingBackend,
    _normalize_rows,
)
from repo_context.evaluation.phase7c4 import (
    DEFAULT_INPUT_PATHS,
    FROZEN_EVIDENCE_SHA256,
    deterministic_method_fingerprint,
    validate_phase8_protocol_lock,
    verify_frozen_evidence,
)
from repo_context.evaluation.phase8a import (
    EXPECTED_DENSE_MAX_SEQ_LENGTH,
    EXPECTED_DENSE_REVISION,
    EXPECTED_EMBEDDING_DIMENSION,
    EXPECTED_TEST_PATH,
    EXPECTED_TEST_TASK_COUNT,
    FINAL_GIT_COMMIT,
    FINAL_GIT_TAG,
    FINAL_METHOD_FINGERPRINT,
    ReadinessTask,
    audit_dense_cache_entry,
    dense_cache_metadata,
)
from repo_context.index import RepoIndex
from repo_context.retrievers import candidate_identity

PHASE = "8A-GPU"
CAMPAIGN = "locked_test90_final_evaluation"
PHASE8A_READINESS_TAG = "phase8a-readiness"
PHASE8A_READINESS_COMMIT = "26a97ba7f4f35b78ee9515b04940310f1588c3a7"

FROZEN_METHOD_PATHS = (
    "repo_context/chunker.py",
    "repo_context/dense.py",
    "repo_context/evaluation/evaluator.py",
    "repo_context/hybrid.py",
    "repo_context/index.py",
    "repo_context/repocontext_v1.py",
    "repo_context/retrievers.py",
    "repo_context/scanner.py",
    "repo_context/schema.py",
    "repo_context/structure_graph.py",
)

FORBIDDEN_ARTIFACT_KEYS = {
    "filehit",
    "filerecall",
    "filemrr",
    "symbolhit",
    "symbolrecall",
    "symbolmrr",
    "gold_rank",
    "best_gold_rank",
    "method_winner",
    "method_comparison",
}
ALLOWED_FALSE_GUARDS = {
    "test90_metrics_computed",
    "test90_gold_ranks_computed",
}


@dataclass(frozen=True)
class EvaluationFreezeVerification:
    current_commit: str
    final_method_commit: str
    readiness_commit: str
    method_fingerprint: str
    frozen_evidence: dict[str, dict[str, str]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "PASS",
            "current_evaluation_commit": self.current_commit,
            "final_method_commit": self.final_method_commit,
            "final_method_tag": FINAL_GIT_TAG,
            "phase8a_readiness_commit": self.readiness_commit,
            "phase8a_readiness_tag": PHASE8A_READINESS_TAG,
            "final_method_fingerprint": self.method_fingerprint,
            "method_files_changed_after_freeze": [],
            "frozen_evidence": self.frozen_evidence,
        }


@dataclass(frozen=True)
class ReadinessContract:
    manifest: dict[str, Any]
    tasks: tuple[ReadinessTask, ...]
    inventory: dict[str, dict[str, Any]]
    dense_audit: dict[str, Any]
    cache_classification: dict[str, Any]


def verify_evaluation_descendant(
    *,
    method_manifest_path: str | Path = "data/phase7c4/repocontext_v1_final_manifest.json",
    phase8_lock_path: str | Path = "data/phase7c4/phase8_protocol_lock.json",
    frozen_input_paths: Mapping[str, str | Path] = DEFAULT_INPUT_PATHS,
) -> EvaluationFreezeVerification:
    current_commit = _git_output(("rev-parse", "HEAD"))
    final_commit = _git_output(("rev-parse", f"{FINAL_GIT_TAG}^{{commit}}"))
    readiness_commit = _git_output(
        ("rev-parse", f"{PHASE8A_READINESS_TAG}^{{commit}}")
    )
    method_manifest = _read_json(method_manifest_path)
    phase8_lock = _read_json(phase8_lock_path)
    fingerprint = method_manifest.get("repocontext_v1_method_fingerprint_sha256")
    recomputed_fingerprint = deterministic_method_fingerprint(
        method_manifest["fingerprint_inputs"]
    )
    if recomputed_fingerprint != fingerprint:
        raise ValueError("Final method semantic fingerprint does not reproduce.")
    validate_phase8_protocol_lock(phase8_lock)
    changed_method_files = _git_output(
        ("diff", "--name-only", f"{FINAL_GIT_COMMIT}..HEAD", "--", *FROZEN_METHOD_PATHS)
    ).splitlines()
    working_tree_method_changes = _git_output(
        ("status", "--porcelain", "--", *FROZEN_METHOD_PATHS)
    ).splitlines()
    validate_evaluation_descendant_values(
        current_commit=current_commit,
        final_tag_commit=final_commit,
        readiness_tag_commit=readiness_commit,
        final_is_ancestor=_git_is_ancestor(FINAL_GIT_COMMIT, current_commit),
        readiness_is_ancestor=_git_is_ancestor(readiness_commit, current_commit),
        method_fingerprint=fingerprint,
        phase8_lock_fingerprint=(
            phase8_lock.get("final_method", {}).get(
                "repocontext_v1_method_fingerprint_sha256"
            )
        ),
        changed_method_files=[*changed_method_files, *working_tree_method_changes],
    )
    evidence = verify_frozen_evidence(frozen_input_paths)
    if {key: item["sha256"] for key, item in evidence.items()} != FROZEN_EVIDENCE_SHA256:
        raise ValueError("Frozen Phase 7 evidence differs from the final method manifest.")
    return EvaluationFreezeVerification(
        current_commit=current_commit,
        final_method_commit=final_commit,
        readiness_commit=readiness_commit,
        method_fingerprint=str(fingerprint),
        frozen_evidence=evidence,
    )


def validate_evaluation_descendant_values(
    *,
    current_commit: str,
    final_tag_commit: str,
    readiness_tag_commit: str,
    final_is_ancestor: bool,
    readiness_is_ancestor: bool,
    method_fingerprint: str | None,
    phase8_lock_fingerprint: str | None,
    changed_method_files: Sequence[str],
) -> None:
    checks = {
        "final_tag_commit": (FINAL_GIT_COMMIT, final_tag_commit),
        "readiness_tag_commit": (PHASE8A_READINESS_COMMIT, readiness_tag_commit),
        "final_is_ancestor": (True, final_is_ancestor),
        "readiness_is_ancestor": (True, readiness_is_ancestor),
        "method_fingerprint": (FINAL_METHOD_FINGERPRINT, method_fingerprint),
        "phase8_lock_fingerprint": (
            FINAL_METHOD_FINGERPRINT,
            phase8_lock_fingerprint,
        ),
        "method_files_unchanged": ([], list(changed_method_files)),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    if mismatches:
        raise ValueError(
            f"Frozen method/evaluation descendant verification failed at {current_commit}: "
            f"{mismatches}"
        )


def load_readiness_contract(
    readiness_dir: str | Path,
    test_path: str | Path,
) -> ReadinessContract:
    root = Path(readiness_dir)
    normalized_test_path = Path(test_path).as_posix().lower()
    if not normalized_test_path.endswith(EXPECTED_TEST_PATH.lower()):
        raise ValueError(
            f"Phase 8A-GPU accepts only the locked Test90 input at {EXPECTED_TEST_PATH}."
        )
    manifest = _read_json(root / "readiness_manifest.json")
    rows = _read_jsonl(root / "test90_candidate_inventory.jsonl")
    dense_audit = _read_json(root / "dense_cache_audit.json")
    cache_classification = _read_json(root / "cache_miss_classification.json")
    tasks = _load_execution_tasks(test_path)
    inventory = {str(row["instance_id"]): row for row in rows}
    validate_readiness_contract(
        manifest,
        tasks,
        inventory,
        dense_audit=dense_audit,
        cache_classification=cache_classification,
    )
    return ReadinessContract(
        manifest,
        tuple(tasks),
        inventory,
        dense_audit,
        cache_classification,
    )


def validate_readiness_contract(
    manifest: Mapping[str, Any],
    tasks: Sequence[ReadinessTask],
    inventory: Mapping[str, Mapping[str, Any]],
    *,
    dense_audit: Mapping[str, Any] | None = None,
    cache_classification: Mapping[str, Any] | None = None,
) -> None:
    expected_ids = [task.instance_id for task in tasks]
    checks = {
        "phase": ("8A", manifest.get("phase")),
        "campaign": (CAMPAIGN, manifest.get("campaign")),
        "status": ("GPU_REQUIRED", manifest.get("status")),
        "method_fingerprint": (
            FINAL_METHOD_FINGERPRINT,
            manifest.get("final_method_fingerprint"),
        ),
        "test_task_count": (EXPECTED_TEST_TASK_COUNT, manifest.get("test_task_count")),
        "checkout_ready_count": (
            EXPECTED_TEST_TASK_COUNT,
            manifest.get("checkout_ready_count"),
        ),
        "graph_ready_count": (
            EXPECTED_TEST_TASK_COUNT,
            manifest.get("graph_ready_count"),
        ),
        "formal_structure_loss_count": (
            0,
            manifest.get("formal_structure_loss_count"),
        ),
        "dense_cache_valid_count": (7, manifest.get("dense_cache_valid_count")),
        "dense_cache_missing_count": (83, manifest.get("dense_cache_missing_count")),
        "dense_cache_invalid_count": (0, manifest.get("dense_cache_invalid_count")),
        "candidate_total": (1_294_020, manifest.get("candidate_total")),
        "rows_requiring_new_encoding": (
            1_223_343,
            manifest.get("gpu_workload", {}).get("rows_requiring_new_encoding"),
        ),
        "test90_accessed": (True, manifest.get("test90_accessed")),
        "test90_metrics_computed": (False, manifest.get("test90_metrics_computed")),
        "test90_gold_ranks_computed": (
            False,
            manifest.get("test90_gold_ranks_computed"),
        ),
        "task_rows": (EXPECTED_TEST_TASK_COUNT, len(tasks)),
        "inventory_rows": (EXPECTED_TEST_TASK_COUNT, len(inventory)),
        "inventory_membership": (sorted(expected_ids), sorted(inventory)),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    if len(set(expected_ids)) != len(expected_ids):
        mismatches["unique_test_ids"] = {
            "expected": len(expected_ids),
            "observed": len(set(expected_ids)),
        }
    assert_metric_firewall(manifest)
    assert_metric_firewall(list(inventory.values()))
    if dense_audit is not None:
        dense_checks = {
            "dense_audit_task_count": (90, dense_audit.get("task_count")),
            "dense_audit_valid": (7, dense_audit.get("valid_cache_count")),
            "dense_audit_missing": (83, dense_audit.get("missing_cache_count")),
            "dense_audit_invalid": (0, dense_audit.get("invalid_cache_count")),
            "dense_audit_fingerprint_mismatch": (
                0,
                dense_audit.get("fingerprint_mismatch_count"),
            ),
        }
        mismatches.update(
            {
                key: {"expected": expected, "observed": observed}
                for key, (expected, observed) in dense_checks.items()
                if observed != expected
            }
        )
        assert_metric_firewall(dense_audit)
    if cache_classification is not None:
        cache_checks = {
            "ordinary_missing": (
                83,
                cache_classification.get("classification_counts", {}).get(
                    "A_ORDINARY_MISSING_CACHE"
                ),
            ),
            "cross_platform_mismatch_ids": (
                [],
                cache_classification.get("affected_cross_platform_instance_ids"),
            ),
            "unexplained_mismatch_ids": (
                [],
                cache_classification.get("unexplained_mismatch_instance_ids"),
            ),
        }
        mismatches.update(
            {
                key: {"expected": expected, "observed": observed}
                for key, (expected, observed) in cache_checks.items()
                if observed != expected
            }
        )
        assert_metric_firewall(cache_classification)
    if mismatches:
        raise ValueError(f"Phase 8A readiness contract mismatch: {mismatches}")


def verify_inventory_row(
    task: ReadinessTask,
    index: RepoIndex,
    fingerprint: str,
    expected: Mapping[str, Any],
) -> None:
    checks = {
        "instance_id": (task.instance_id, expected.get("instance_id")),
        "repo": (task.repo, expected.get("repo")),
        "base_commit": (task.base_commit, expected.get("base_commit")),
        "candidate_count": (expected.get("candidate_count"), len(index.chunks)),
        "candidate_fingerprint": (
            expected.get("candidate_fingerprint"),
            fingerprint,
        ),
    }
    mismatches = {
        key: {"expected": expected_value, "observed": observed}
        for key, (expected_value, observed) in checks.items()
        if observed != expected_value
    }
    if mismatches:
        raise ValueError(
            f"Candidate universe differs from Phase 8A for {task.instance_id}: {mismatches}"
        )


def validate_backend(backend: EmbeddingBackend) -> None:
    checks = {
        "model_id": (DENSE_MODEL_ID, backend.model_id),
        "model_revision": (EXPECTED_DENSE_REVISION, backend.model_revision),
        "max_seq_length": (EXPECTED_DENSE_MAX_SEQ_LENGTH, backend.max_seq_length),
        "embedding_dimension": (
            EXPECTED_EMBEDDING_DIMENSION,
            backend.embedding_dimension,
        ),
        "cuda_device": (True, str(backend.device).lower().startswith("cuda")),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    if mismatches:
        raise ValueError(f"Frozen Dense backend verification failed: {mismatches}")


def materialize_candidate_cache(
    task: ReadinessTask,
    index: RepoIndex,
    fingerprint: str,
    *,
    backend: EmbeddingBackend,
    cache_dir: str | Path,
    batch_sizes: Sequence[int] = (4, 2, 1),
) -> dict[str, Any]:
    validate_backend(backend)
    metadata = dense_cache_metadata(index, fingerprint)
    cache = DenseEmbeddingCache(cache_dir)
    paths = cache.paths_for(metadata)
    if cache.load(metadata) is not None:
        return {
            "instance_id": task.instance_id,
            "repo": task.repo,
            "candidate_count": len(index.chunks),
            "candidate_fingerprint": fingerprint,
            "cache_valid_before": True,
            "cache_valid_after": True,
            "encoded_row_count": 0,
            "reused_row_count": len(index.chunks),
            "encoding_seconds": 0.0,
            "embedding_dimension": EXPECTED_EMBEDDING_DIMENSION,
            "saved_cache_path": paths.path.as_posix(),
            "cache_size_bytes": _directory_size(paths.path),
            "batch_size": None,
            "truncated_document_count": None,
            "truncated_document_ratio": None,
            "recovered_after_interruption": False,
            "status": "reused_valid_cache",
        }
    if paths.path.exists():
        raise ValueError(
            f"Refusing to overwrite invalid exact cache for {task.instance_id}: {paths.path}"
        )

    ordered = sorted(index.chunks, key=candidate_identity)
    documents = [chunk.text for chunk in ordered]
    token_counts = [backend.count_tokens(text) for text in documents]
    sizes = _normalized_batch_sizes(batch_sizes)
    embeddings: np.ndarray | None = None
    elapsed = 0.0
    used_batch_size: int | None = None
    last_oom: RuntimeError | None = None
    for batch_size in sizes:
        started = time.perf_counter()
        try:
            values = backend.encode_documents(documents, batch_size=batch_size)
            elapsed += time.perf_counter() - started
            embeddings = np.asarray(values, dtype=np.float32)
            used_batch_size = batch_size
            break
        except RuntimeError as exc:
            elapsed += time.perf_counter() - started
            if not _is_cuda_oom(exc):
                raise
            last_oom = exc
            _empty_cuda_cache()
    if embeddings is None:
        raise RuntimeError(
            f"Dense encoding exhausted batch sizes {sizes} for {task.instance_id}"
        ) from last_oom
    expected_shape = (len(ordered), EXPECTED_EMBEDDING_DIMENSION)
    if embeddings.shape != expected_shape:
        raise ValueError(
            f"Dense document shape mismatch for {task.instance_id}: "
            f"{embeddings.shape} != {expected_shape}"
        )
    embeddings = _normalize_rows(embeddings)
    _save_cache_atomically(cache, metadata, embeddings)
    loaded = cache.load(metadata)
    if loaded is None or loaded.shape != expected_shape:
        raise ValueError(f"Saved Dense cache failed validation for {task.instance_id}")
    del loaded
    truncated = sum(count > EXPECTED_DENSE_MAX_SEQ_LENGTH for count in token_counts)
    return {
        "instance_id": task.instance_id,
        "repo": task.repo,
        "candidate_count": len(ordered),
        "candidate_fingerprint": fingerprint,
        "cache_valid_before": False,
        "cache_valid_after": True,
        "encoded_row_count": len(ordered),
        "reused_row_count": 0,
        "encoding_seconds": elapsed,
        "embedding_dimension": EXPECTED_EMBEDDING_DIMENSION,
        "saved_cache_path": paths.path.as_posix(),
        "cache_size_bytes": _directory_size(paths.path),
        "batch_size": used_batch_size,
        "truncated_document_count": truncated,
        "truncated_document_ratio": truncated / max(1, len(ordered)),
        "max_document_token_count": max(token_counts, default=0),
        "recovered_after_interruption": False,
        "status": "encoded_and_validated",
    }


def reused_cache_record(
    task: ReadinessTask,
    inventory: Mapping[str, Any],
    audit_record: Mapping[str, Any],
    *,
    recovered_after_interruption: bool = False,
) -> dict[str, Any]:
    candidate_count = int(inventory["candidate_count"])
    return {
        "instance_id": task.instance_id,
        "repo": task.repo,
        "candidate_count": candidate_count,
        "candidate_fingerprint": inventory["candidate_fingerprint"],
        "cache_valid_before": not recovered_after_interruption,
        "cache_valid_after": True,
        "encoded_row_count": candidate_count if recovered_after_interruption else 0,
        "reused_row_count": 0 if recovered_after_interruption else candidate_count,
        "encoding_seconds": None if recovered_after_interruption else 0.0,
        "embedding_dimension": EXPECTED_EMBEDDING_DIMENSION,
        "saved_cache_path": audit_record["cache_path"],
        "cache_size_bytes": _directory_size(Path(audit_record["cache_path"])),
        "batch_size": None,
        "truncated_document_count": None,
        "truncated_document_ratio": None,
        "recovered_after_interruption": recovered_after_interruption,
        "status": (
            "recovered_valid_cache_after_interruption"
            if recovered_after_interruption
            else "reused_valid_cache"
        ),
    }


def build_progress_manifest(
    *,
    initial_valid: int,
    inventory: Mapping[str, Mapping[str, Any]],
    records: Mapping[str, Mapping[str, Any]],
    failed_instance_ids: Iterable[str] = (),
    active_instance_id: str | None = None,
) -> dict[str, Any]:
    completed = sorted(
        instance_id
        for instance_id, record in records.items()
        if record.get("cache_valid_after") is True
    )
    completed_set = set(completed)
    rows_encoded = sum(
        int(record.get("encoded_row_count") or 0) for record in records.values()
    )
    rows_remaining = sum(
        int(row["candidate_count"])
        for instance_id, row in inventory.items()
        if instance_id not in completed_set
    )
    return {
        "phase": PHASE,
        "campaign": CAMPAIGN,
        "total_test_tasks": EXPECTED_TEST_TASK_COUNT,
        "initial_valid": initial_valid,
        "current_valid": len(completed),
        "remaining_missing": EXPECTED_TEST_TASK_COUNT - len(completed),
        "rows_encoded_so_far": rows_encoded,
        "rows_remaining": rows_remaining,
        "completed_instance_ids": completed,
        "failed_instance_ids": sorted(set(failed_instance_ids)),
        "active_instance_id": active_instance_id,
        "method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "test90_metrics_computed": False,
        "test90_gold_ranks_computed": False,
        "updated_at_unix": time.time(),
    }


def build_storage_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    valid = [record for record in records if record.get("cache_valid_after") is True]
    by_repo: dict[str, int] = defaultdict(int)
    for record in valid:
        by_repo[str(record["repo"])] += int(record["cache_size_bytes"])
    largest = max(valid, key=lambda item: int(item["cache_size_bytes"]), default=None)
    return {
        "phase": PHASE,
        "test90_cache_storage_bytes": sum(
            int(record["cache_size_bytes"]) for record in valid
        ),
        "new_storage_written_bytes": sum(
            int(record["cache_size_bytes"])
            for record in valid
            if int(record.get("encoded_row_count") or 0) > 0
        ),
        "per_repository_cache_bytes": dict(sorted(by_repo.items())),
        "largest_individual_cache": (
            {
                "instance_id": largest["instance_id"],
                "repo": largest["repo"],
                "cache_size_bytes": largest["cache_size_bytes"],
                "cache_path": largest["saved_cache_path"],
            }
            if largest is not None
            else None
        ),
        "embedding_arrays_in_artifacts": False,
    }


def build_encoding_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_repo: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {
            "encoded_task_count": 0,
            "encoded_row_count": 0,
            "reused_row_count": 0,
            "encoding_seconds": 0.0,
            "truncated_document_count": 0,
            "truncation_diagnostics_task_count": 0,
        }
    )
    for record in records:
        values = by_repo[str(record["repo"])]
        encoded_rows = int(record.get("encoded_row_count") or 0)
        values["encoded_task_count"] += int(encoded_rows > 0)
        values["encoded_row_count"] += encoded_rows
        values["reused_row_count"] += int(record.get("reused_row_count") or 0)
        if record.get("encoding_seconds") is not None:
            values["encoding_seconds"] += float(record["encoding_seconds"])
        if record.get("truncated_document_count") is not None:
            values["truncated_document_count"] += int(
                record["truncated_document_count"]
            )
            values["truncation_diagnostics_task_count"] += 1
    known_truncation = [
        record
        for record in records
        if record.get("truncated_document_count") is not None
    ]
    return {
        "encoded_task_count": sum(
            int(int(record.get("encoded_row_count") or 0) > 0) for record in records
        ),
        "encoded_row_count": sum(
            int(record.get("encoded_row_count") or 0) for record in records
        ),
        "reused_row_count": sum(
            int(record.get("reused_row_count") or 0) for record in records
        ),
        "encoding_seconds": sum(
            float(record["encoding_seconds"])
            for record in records
            if record.get("encoding_seconds") is not None
        ),
        "truncated_document_count": sum(
            int(record["truncated_document_count"]) for record in known_truncation
        ),
        "truncation_diagnostics_task_count": len(known_truncation),
        "per_repository": dict(sorted(by_repo.items())),
    }


def reproducibility_spot_check(
    task: ReadinessTask,
    index: RepoIndex,
    fingerprint: str,
    *,
    cache_dir: str | Path,
    size_class: str,
) -> dict[str, Any]:
    metadata = dense_cache_metadata(index, fingerprint)
    cache = DenseEmbeddingCache(cache_dir)
    values = cache.load(metadata)
    if values is None:
        raise ValueError(f"Spot-check cache failed to load for {task.instance_id}")
    row_norms = np.linalg.norm(values, axis=1)
    normalized = bool(
        values.shape[0] == 0
        or np.allclose(row_norms, np.ones_like(row_norms), atol=1e-4)
    )
    result = {
        "instance_id": task.instance_id,
        "repo": task.repo,
        "size_class": size_class,
        "candidate_count": len(index.chunks),
        "candidate_fingerprint": fingerprint,
        "cache_candidate_fingerprint": metadata["candidate_fingerprint"],
        "cache_load_success": True,
        "embedding_row_count": int(values.shape[0]),
        "embedding_dimension": int(values.shape[1]),
        "model_id": metadata["model_id"],
        "model_revision": metadata["model_revision"],
        "max_seq_length": metadata["max_seq_length"],
        "normalize_embeddings": metadata["normalize_embeddings"],
        "row_norms_valid": normalized,
        "status": "PASS" if normalized else "FAIL",
    }
    if result["embedding_row_count"] != len(index.chunks):
        raise ValueError(f"Spot-check row count mismatch for {task.instance_id}")
    if result["embedding_dimension"] != EXPECTED_EMBEDDING_DIMENSION or not normalized:
        raise ValueError(f"Spot-check embedding validation failed for {task.instance_id}")
    return result


def select_spot_check_ids(inventory: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    ordered = sorted(
        inventory.values(),
        key=lambda row: (int(row["candidate_count"]), str(row["instance_id"])),
    )
    return {
        "small": str(ordered[0]["instance_id"]),
        "medium": str(ordered[len(ordered) // 2]["instance_id"]),
        "large": str(ordered[-1]["instance_id"]),
    }


def gpu_environment() -> dict[str, Any]:
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError("PyTorch is required for Phase 8A-GPU.") from exc
    cuda_available = bool(torch.cuda.is_available())
    result = {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "pytorch_version": torch.__version__,
        "transformers_version": _package_version("transformers"),
        "sentence_transformers_version": _package_version("sentence-transformers"),
        "cuda_available": cuda_available,
        "cuda_runtime": torch.version.cuda,
        "gpu_model": torch.cuda.get_device_name(0) if cuda_available else None,
        "total_vram_bytes": (
            int(torch.cuda.get_device_properties(0).total_memory)
            if cuda_available
            else None
        ),
    }
    if not cuda_available:
        raise RuntimeError("CUDA is unavailable; refusing large CPU candidate encoding.")
    return result


def build_final_manifest(
    *,
    freeze: EvaluationFreezeVerification,
    environment: Mapping[str, Any],
    initial_valid_count: int,
    final_audit: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    storage: Mapping[str, Any],
    status: str,
) -> dict[str, Any]:
    encoded = [record for record in records if int(record.get("encoded_row_count") or 0) > 0]
    encoding_summary = build_encoding_summary(records)
    manifest = {
        "phase": PHASE,
        "campaign": CAMPAIGN,
        "evaluation_freeze": freeze.to_dict(),
        "gpu_environment": dict(environment),
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "test_task_count": EXPECTED_TEST_TASK_COUNT,
        "initial_dense_valid_count": initial_valid_count,
        "final_dense_valid_count": final_audit["valid_cache_count"],
        "encoded_task_count": len(encoded),
        "encoded_row_count": sum(int(record["encoded_row_count"]) for record in encoded),
        "encoding_summary": encoding_summary,
        "candidate_fingerprint_mismatch_count": final_audit[
            "candidate_fingerprint_mismatch_count"
        ],
        "cache_storage_bytes": storage["test90_cache_storage_bytes"],
        "test90_accessed": True,
        "test90_metrics_computed": False,
        "test90_gold_ranks_computed": False,
        "test90_results_used_for_tuning": False,
        "method_modified_after_freeze": False,
        "query_embeddings_computed": False,
        "retrieval_ranking_executed": False,
        "status": status,
    }
    assert_metric_firewall(manifest)
    return manifest


def summarize_final_audit(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    classification_counts = Counter(record["miss_classification"] for record in records)
    mismatches = [
        record["instance_id"]
        for record in records
        if not record.get("candidate_fingerprint_match", False)
    ]
    return {
        "phase": PHASE,
        "task_count": len(records),
        "available_cache_count": sum(bool(record["cache_available"]) for record in records),
        "valid_cache_count": sum(bool(record["cache_valid"]) for record in records),
        "missing_cache_count": sum(not bool(record["cache_available"]) for record in records),
        "invalid_cache_count": sum(
            bool(record["cache_available"]) and not bool(record["cache_valid"])
            for record in records
        ),
        "candidate_fingerprint_mismatch_count": len(mismatches),
        "candidate_fingerprint_mismatch_instance_ids": mismatches,
        "classification_counts": dict(sorted(classification_counts.items())),
        "records": list(records),
        "query_embeddings_computed": False,
        "retrieval_ranking_executed": False,
    }


def assert_metric_firewall(payload: Any) -> None:
    violations: list[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, Mapping):
            for key, item in value.items():
                key_text = str(key)
                lowered = key_text.lower()
                current = f"{path}.{key_text}" if path else key_text
                if lowered in ALLOWED_FALSE_GUARDS:
                    if item is not False:
                        violations.append(current)
                elif lowered in FORBIDDEN_ARTIFACT_KEYS:
                    violations.append(current)
                walk(item, current)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{path}[{index}]")

    walk(payload, "")
    if violations:
        raise ValueError(f"Phase 8A-GPU metric firewall violation: {violations[:10]}")


def scan_artifact_metric_firewall(output_dir: str | Path) -> None:
    root = Path(output_dir)
    violations: list[str] = []
    for path in sorted(root.iterdir()):
        if path.suffix not in {".json", ".jsonl", ".md"}:
            continue
        if path.suffix == ".json":
            try:
                assert_metric_firewall(_read_json(path))
            except ValueError as exc:
                violations.append(f"{path.name}:{exc}")
        elif path.suffix == ".jsonl":
            try:
                assert_metric_firewall(_read_jsonl(path))
            except ValueError as exc:
                violations.append(f"{path.name}:{exc}")
        else:
            lowered = path.read_text(encoding="utf-8").lower()
            lowered = lowered.replace("test90_gold_ranks_computed = false", "")
            for marker in sorted(FORBIDDEN_ARTIFACT_KEYS):
                if marker in lowered:
                    violations.append(f"{path.name}:{marker}")
    if violations:
        raise ValueError(f"Phase 8A-GPU artifact metric firewall failed: {violations}")


def write_json_atomic(path: str | Path, payload: Mapping[str, Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    assert_metric_firewall(payload)
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temporary, target)
    return target


def write_jsonl_atomic(path: str | Path, rows: Sequence[Mapping[str, Any]]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    assert_metric_firewall(list(rows))
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(temporary, target)
    return target


def render_summary(manifest: Mapping[str, Any], storage: Mapping[str, Any]) -> str:
    return "\n".join(
        [
            "# Phase 8A-GPU Dense Cache Materialization",
            "",
            "Candidate-document cache materialization only. No Test retrieval evaluation was run.",
            "",
            f"- Status: **{manifest['status']}**",
            f"- Initial valid caches: {manifest['initial_dense_valid_count']}/90",
            f"- Final valid caches: {manifest['final_dense_valid_count']}/90",
            f"- Encoded tasks: {manifest['encoded_task_count']}",
            f"- Encoded rows: {manifest['encoded_row_count']}",
            f"- Candidate fingerprint mismatches: {manifest['candidate_fingerprint_mismatch_count']}",
            f"- Test90 cache storage bytes: {storage['test90_cache_storage_bytes']}",
            "",
            "## Access Semantics",
            "",
            "- `test90_accessed = true`",
            "- `test90_metrics_computed = false`",
            "- `test90_gold_ranks_computed = false`",
            "- `query_embeddings_computed = false`",
            "- `retrieval_ranking_executed = false`",
            "",
        ]
    )


def write_text_atomic(path: str | Path, text: str) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temporary, target)
    return target


def load_existing_records(path: str | Path) -> dict[str, dict[str, Any]]:
    target = Path(path)
    if not target.is_file():
        return {}
    rows = _read_jsonl(target)
    assert_metric_firewall(rows)
    return {str(row["instance_id"]): row for row in rows}


def load_existing_progress(path: str | Path) -> dict[str, Any] | None:
    target = Path(path)
    if not target.is_file():
        return None
    payload = _read_json(target)
    assert_metric_firewall(payload)
    if payload.get("method_fingerprint") != FINAL_METHOD_FINGERPRINT:
        raise ValueError("Existing materialization progress uses another method fingerprint.")
    return payload


def _save_cache_atomically(
    cache: DenseEmbeddingCache,
    metadata: dict[str, Any],
    embeddings: np.ndarray,
) -> None:
    paths = cache.paths_for(metadata)
    if paths.path.exists():
        raise ValueError(f"Refusing to replace existing cache directory: {paths.path}")
    paths.path.parent.mkdir(parents=True, exist_ok=True)
    temporary = paths.path.parent / f".{paths.path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex}"
    try:
        temporary.mkdir(parents=False, exist_ok=False)
        np.save(temporary / "embeddings.npy", np.asarray(embeddings, dtype=np.float32))
        (temporary / "metadata.json").write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        os.replace(temporary, paths.path)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def _normalized_batch_sizes(values: Sequence[int]) -> tuple[int, ...]:
    result: list[int] = []
    for value in values:
        if value not in {1, 2, 4}:
            raise ValueError("Phase 8A-GPU batch size must be one of 4, 2, or 1.")
        if value not in result:
            result.append(value)
    if not result:
        raise ValueError("At least one batch size is required.")
    return tuple(result)


def _is_cuda_oom(exc: RuntimeError) -> bool:
    text = str(exc).lower()
    return "out of memory" in text and ("cuda" in text or "gpu" in text)


def _empty_cuda_cache() -> None:
    try:
        import torch
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _load_execution_tasks(path: str | Path) -> list[ReadinessTask]:
    tasks: list[ReadinessTask] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            tasks.append(
                ReadinessTask(
                    instance_id=str(row["instance_id"]),
                    repo=str(row["repo"]),
                    base_commit=str(row["base_commit"]),
                )
            )
    if len(tasks) != EXPECTED_TEST_TASK_COUNT:
        raise ValueError(f"Phase 8A-GPU requires exactly 90 Test tasks, got {len(tasks)}")
    return tasks


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _directory_size(path: Path) -> int:
    if not path.is_dir():
        return 0
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def _read_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    with Path(path).open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _git_output(args: tuple[str, ...]) -> str:
    result = subprocess.run(
        ["git", *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


def _git_is_ancestor(ancestor: str, descendant: str) -> bool:
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        check=False,
        capture_output=True,
    )
    return result.returncode == 0


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
