from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from repo_context.dense import DENSE_MODEL_ID
from repo_context.evaluation.metrics import candidate_fingerprint
from repo_context.evaluation.phase8a import (
    EXPECTED_DENSE_MAX_SEQ_LENGTH,
    EXPECTED_DENSE_REVISION,
    EXPECTED_EMBEDDING_DIMENSION,
    FINAL_GIT_COMMIT,
    FINAL_METHOD_FINGERPRINT,
)
from repo_context.evaluation.phase8a_gpu import (
    PHASE8A_READINESS_COMMIT,
    ReadinessTask,
    assert_metric_firewall,
    build_encoding_summary,
    build_progress_manifest,
    build_storage_summary,
    load_existing_progress,
    materialize_candidate_cache,
    reproducibility_spot_check,
    scan_artifact_metric_firewall,
    select_spot_check_ids,
    validate_evaluation_descendant_values,
    validate_readiness_contract,
    write_json_atomic,
)
from repo_context.index import RepoIndex
from repo_context.schema import CodeChunk


def test_descendant_freeze_accepts_evaluation_only_commit():
    validate_evaluation_descendant_values(
        current_commit="evaluation-commit",
        final_tag_commit=FINAL_GIT_COMMIT,
        readiness_tag_commit=PHASE8A_READINESS_COMMIT,
        final_is_ancestor=True,
        readiness_is_ancestor=True,
        method_fingerprint=FINAL_METHOD_FINGERPRINT,
        phase8_lock_fingerprint=FINAL_METHOD_FINGERPRINT,
        changed_method_files=[],
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("final_is_ancestor", False),
        ("readiness_is_ancestor", False),
        ("method_fingerprint", "changed"),
        ("changed_method_files", ["repo_context/repocontext_v1.py"]),
    ],
)
def test_descendant_freeze_rejects_method_or_history_change(field: str, value):
    arguments = {
        "current_commit": "evaluation-commit",
        "final_tag_commit": FINAL_GIT_COMMIT,
        "readiness_tag_commit": PHASE8A_READINESS_COMMIT,
        "final_is_ancestor": True,
        "readiness_is_ancestor": True,
        "method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "phase8_lock_fingerprint": FINAL_METHOD_FINGERPRINT,
        "changed_method_files": [],
    }
    arguments[field] = value
    with pytest.raises(ValueError, match="descendant verification failed"):
        validate_evaluation_descendant_values(**arguments)


def test_readiness_contract_requires_frozen_90_task_inventory():
    tasks, inventory = _contract_rows()
    validate_readiness_contract(_manifest(), tasks, inventory)
    bad = dict(inventory)
    bad.pop("task-089")
    with pytest.raises(ValueError, match="readiness contract mismatch"):
        validate_readiness_contract(_manifest(), tasks, bad)


def test_document_materialization_never_calls_query_encoder(tmp_path: Path):
    backend = FakeBackend()
    index = _index([_chunk("src/a.py", "foo", "alpha beta")])
    task = ReadinessTask("task", "owner/repo", "abc")
    fingerprint = candidate_fingerprint(index.chunks)

    record = materialize_candidate_cache(
        task,
        index,
        fingerprint,
        backend=backend,
        cache_dir=tmp_path,
        batch_sizes=(4, 2, 1),
    )

    assert record["cache_valid_after"] is True
    assert record["encoded_row_count"] == 1
    assert backend.document_calls == [4]
    assert backend.query_calls == 0
    assert not list(tmp_path.glob(".*.tmp-*"))


def test_materialization_falls_back_only_on_cuda_oom(tmp_path: Path):
    backend = FakeBackend(oom_batches={4})
    index = _index([_chunk("src/a.py", "foo", "alpha")])
    record = materialize_candidate_cache(
        ReadinessTask("task", "owner/repo", "abc"),
        index,
        candidate_fingerprint(index.chunks),
        backend=backend,
        cache_dir=tmp_path,
        batch_sizes=(4, 2, 1),
    )
    assert backend.document_calls == [4, 2]
    assert record["batch_size"] == 2


def test_valid_cache_is_reused_without_reencoding(tmp_path: Path):
    backend = FakeBackend()
    index = _index([_chunk("src/a.py", "foo", "alpha")])
    task = ReadinessTask("task", "owner/repo", "abc")
    fingerprint = candidate_fingerprint(index.chunks)
    materialize_candidate_cache(
        task,
        index,
        fingerprint,
        backend=backend,
        cache_dir=tmp_path,
    )
    second = materialize_candidate_cache(
        task,
        index,
        fingerprint,
        backend=backend,
        cache_dir=tmp_path,
    )
    assert backend.document_calls == [4]
    assert second["status"] == "reused_valid_cache"
    assert second["encoded_row_count"] == 0


def test_progress_manifest_is_resumable_and_metric_safe(tmp_path: Path):
    _, inventory = _contract_rows()
    record = {
        "instance_id": "task-000",
        "cache_valid_after": True,
        "encoded_row_count": 10,
    }
    progress = build_progress_manifest(
        initial_valid=7,
        inventory=inventory,
        records={"task-000": record},
        active_instance_id="task-001",
    )
    assert progress["current_valid"] == 1
    assert progress["remaining_missing"] == 89
    assert progress["rows_encoded_so_far"] == 10
    assert progress["test90_metrics_computed"] is False
    path = write_json_atomic(tmp_path / "materialization_progress.json", progress)
    assert load_existing_progress(path) == progress


@pytest.mark.parametrize(
    "payload",
    [
        {"FileHit": 1.0},
        {"best_gold_rank": 1},
        {"nested": [{"method_comparison": {}}]},
        {"test90_gold_ranks_computed": True},
    ],
)
def test_metric_firewall_rejects_performance_fields(payload):
    with pytest.raises(ValueError, match="metric firewall"):
        assert_metric_firewall(payload)


def test_metric_firewall_allows_required_false_guards(tmp_path: Path):
    payload = {
        "test90_metrics_computed": False,
        "test90_gold_ranks_computed": False,
    }
    write_json_atomic(tmp_path / "final_manifest.json", payload)
    (tmp_path / "summary.md").write_text(
        "`test90_gold_ranks_computed = false`\n", encoding="utf-8"
    )
    scan_artifact_metric_firewall(tmp_path)


def test_spot_check_validates_shape_dimension_and_normalization(tmp_path: Path):
    backend = FakeBackend()
    index = _index([_chunk("src/a.py", "foo", "alpha")])
    task = ReadinessTask("task", "owner/repo", "abc")
    fingerprint = candidate_fingerprint(index.chunks)
    materialize_candidate_cache(
        task,
        index,
        fingerprint,
        backend=backend,
        cache_dir=tmp_path,
    )
    result = reproducibility_spot_check(
        task,
        index,
        fingerprint,
        cache_dir=tmp_path,
        size_class="small",
    )
    assert result["status"] == "PASS"
    assert result["embedding_dimension"] == EXPECTED_EMBEDDING_DIMENSION
    assert result["row_norms_valid"] is True


def test_storage_summary_and_spot_selection_are_deterministic():
    records = [
        {
            "instance_id": "a",
            "repo": "owner/a",
            "cache_valid_after": True,
            "cache_size_bytes": 100,
            "encoded_row_count": 10,
            "saved_cache_path": "cache/a",
        },
        {
            "instance_id": "b",
            "repo": "owner/a",
            "cache_valid_after": True,
            "cache_size_bytes": 50,
            "encoded_row_count": 0,
            "saved_cache_path": "cache/b",
        },
    ]
    summary = build_storage_summary(records)
    assert summary["test90_cache_storage_bytes"] == 150
    assert summary["new_storage_written_bytes"] == 100
    encoding = build_encoding_summary(records)
    assert encoding["encoded_task_count"] == 1
    assert encoding["encoded_row_count"] == 10
    inventory = {
        "a": {"instance_id": "a", "candidate_count": 1},
        "b": {"instance_id": "b", "candidate_count": 2},
        "c": {"instance_id": "c", "candidate_count": 3},
    }
    assert select_spot_check_ids(inventory) == {
        "small": "a",
        "medium": "b",
        "large": "c",
    }


class FakeBackend:
    model_id = DENSE_MODEL_ID
    model_revision = EXPECTED_DENSE_REVISION
    max_seq_length = EXPECTED_DENSE_MAX_SEQ_LENGTH
    device = "cuda:0"
    embedding_dimension = EXPECTED_EMBEDDING_DIMENSION

    def __init__(self, *, oom_batches: set[int] | None = None):
        self.oom_batches = oom_batches or set()
        self.document_calls: list[int] = []
        self.query_calls = 0

    def encode_documents(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.document_calls.append(batch_size)
        if batch_size in self.oom_batches:
            raise RuntimeError("CUDA out of memory")
        values = np.ones((len(texts), EXPECTED_EMBEDDING_DIMENSION), dtype=np.float32)
        return values

    def encode_query(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.query_calls += 1
        raise AssertionError("Phase 8A-GPU must never encode a query")

    def count_tokens(self, text: str) -> int:
        return len(text.split())


def _manifest() -> dict:
    return {
        "phase": "8A",
        "campaign": "locked_test90_final_evaluation",
        "status": "GPU_REQUIRED",
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "test_task_count": 90,
        "checkout_ready_count": 90,
        "graph_ready_count": 90,
        "formal_structure_loss_count": 0,
        "dense_cache_valid_count": 7,
        "dense_cache_missing_count": 83,
        "dense_cache_invalid_count": 0,
        "candidate_total": 1_294_020,
        "gpu_workload": {"rows_requiring_new_encoding": 1_223_343},
        "test90_accessed": True,
        "test90_metrics_computed": False,
        "test90_gold_ranks_computed": False,
    }


def _contract_rows() -> tuple[list[ReadinessTask], dict[str, dict]]:
    tasks = [
        ReadinessTask(f"task-{index:03d}", "owner/repo", f"commit-{index:03d}")
        for index in range(90)
    ]
    inventory = {
        task.instance_id: {
            "instance_id": task.instance_id,
            "repo": task.repo,
            "base_commit": task.base_commit,
            "candidate_count": index + 1,
            "candidate_fingerprint": f"fingerprint-{index:03d}",
        }
        for index, task in enumerate(tasks)
    }
    return tasks, inventory


def _index(chunks: list[CodeChunk]) -> RepoIndex:
    return RepoIndex(Path("."), chunks)


def _chunk(file_path: str, symbol: str, text: str) -> CodeChunk:
    return CodeChunk(
        chunk_id=f"{file_path}:{symbol}:function:1:3",
        file_path=file_path,
        chunk_type="function",
        symbol=symbol,
        start_line=1,
        end_line=3,
        text=text,
        metadata={},
    )
