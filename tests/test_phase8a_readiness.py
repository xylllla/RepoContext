from __future__ import annotations

import json
from pathlib import Path

import pytest

from repo_context.evaluation.phase8a import (
    FINAL_GIT_COMMIT,
    FINAL_GIT_TAG,
    FINAL_METHOD_FINGERPRINT,
    FreezeVerification,
    assert_no_performance_fields,
    determine_readiness_status,
    load_test90_execution_tasks,
    summarize_dense_cache,
    validate_final_freeze_values,
    validate_readiness_manifest,
    verify_final_freeze,
)


def _method_manifest() -> dict:
    return {
        "status": "repocontext_v1_final_method_frozen",
        "test90_accessed": False,
        "repocontext_v1_method_fingerprint_sha256": FINAL_METHOD_FINGERPRINT,
    }


def _phase8_lock() -> dict:
    return {
        "status": "locked_before_test_evaluation",
        "test_input": {
            "path": "data/dataset_v1/final/test.jsonl",
            "expected_task_count": 90,
        },
        "final_method": {
            "repocontext_v1_method_fingerprint_sha256": FINAL_METHOD_FINGERPRINT,
        },
        "test_results_used_for_tuning": False,
    }


def _write_test90(tmp_path: Path, count: int = 90) -> Path:
    path = tmp_path / "data" / "dataset_v1" / "final" / "test.jsonl"
    path.parent.mkdir(parents=True)
    rows = [
        {
            "instance_id": f"owner__repo-{index}",
            "repo": "owner/repo",
            "base_commit": f"{index:040x}",
            "query": "must not be retained",
            "gold_edit_files": ["secret.py"],
        }
        for index in range(count)
    ]
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )
    return path


def _manifest() -> dict:
    return {
        "final_git_commit": FINAL_GIT_COMMIT,
        "final_git_tag": FINAL_GIT_TAG,
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "test90_accessed": True,
        "test90_metrics_computed": False,
        "test90_gold_ranks_computed": False,
        "test90_results_used_for_tuning": False,
        "method_modified_after_freeze": False,
        "retrieval_ranking_executed": False,
        "query_embeddings_computed": False,
        "ablation_executed": False,
    }


def test_a_phase8a_requires_final_commit_tag_and_fingerprint():
    validate_final_freeze_values(
        commit=FINAL_GIT_COMMIT,
        tags=[FINAL_GIT_TAG],
        fingerprint=FINAL_METHOD_FINGERPRINT,
        method_manifest=_method_manifest(),
        phase8_lock=_phase8_lock(),
    )
    with pytest.raises(ValueError, match="freeze verification failed"):
        validate_final_freeze_values(
            commit="wrong",
            tags=[FINAL_GIT_TAG],
            fingerprint=FINAL_METHOD_FINGERPRINT,
            method_manifest=_method_manifest(),
            phase8_lock=_phase8_lock(),
        )


def test_b_only_exactly_90_test_rows_are_accepted(tmp_path: Path):
    tasks = load_test90_execution_tasks(_write_test90(tmp_path))
    assert len(tasks) == 90
    assert tasks[0].__dict__ == {
        "instance_id": "owner__repo-0",
        "repo": "owner/repo",
        "base_commit": "0000000000000000000000000000000000000000",
    }

    with pytest.raises(ValueError, match="exactly 90"):
        load_test90_execution_tasks(_write_test90(tmp_path / "short", count=89))


def test_c_dev_input_is_rejected_before_reading(tmp_path: Path):
    with pytest.raises(ValueError, match="accepts only locked Test90"):
        load_test90_execution_tasks(tmp_path / "data/dataset_v1/final/dev.jsonl")


def test_d_candidate_inventory_rejects_metric_fields():
    assert_no_performance_fields(
        {
            "instance_id": "task",
            "candidate_count": 10,
            "candidate_fingerprint": "abc",
        }
    )
    with pytest.raises(ValueError, match="performance/Gold fields"):
        assert_no_performance_fields({"instance_id": "task", "FileMRR@5": 1.0})


def test_e_graph_readiness_rejects_gold_derived_fields():
    good = {
        "instance_id": "task",
        "graph_signature_sha256": "abc",
        "edge_counts": {"call": 1},
    }
    assert_no_performance_fields(good)
    with pytest.raises(ValueError, match="performance/Gold fields"):
        assert_no_performance_fields({**good, "gold_file_intersection": 1})


def test_f_dense_audit_records_no_retrieval_rankings():
    records = [
        {
            "instance_id": "task",
            "cache_available": True,
            "cache_valid": True,
            "fingerprint_mismatch": False,
        }
    ]
    classifications = [
        {
            "instance_id": "task",
            "classification": "VALID_EXACT_CACHE",
        }
    ]
    summary = summarize_dense_cache(records, classifications)
    assert summary["query_embeddings_computed"] is False
    assert summary["dense_ranking_computed"] is False
    assert "retrieved" not in summary


def test_g_test_metric_keys_are_rejected():
    with pytest.raises(ValueError, match="performance/Gold fields"):
        assert_no_performance_fields({"SymbolHit@5": 0.5})


def test_h_unexplained_fingerprint_mismatch_blocks():
    status, reasons = determine_readiness_status(
        test_task_count=90,
        checkout_ready_count=90,
        graph_ready_count=90,
        formal_structure_loss_count=0,
        dense_valid_count=89,
        classifications=[
            {
                "instance_id": "task",
                "classification": "C_UNEXPLAINED_FINGERPRINT_OR_CACHE_MISMATCH",
                "rows_requiring_new_encoding": 1,
            }
        ],
        rows_to_encode=1,
        cuda_available=False,
    )
    assert status == "BLOCKED"
    assert "unexplained_candidate_fingerprint_or_cache_mismatch" in reasons


def test_i_formal_structural_loss_blocks():
    status, reasons = determine_readiness_status(
        test_task_count=90,
        checkout_ready_count=90,
        graph_ready_count=90,
        formal_structure_loss_count=1,
        dense_valid_count=90,
        classifications=[],
        rows_to_encode=0,
        cuda_available=False,
    )
    assert status == "BLOCKED"
    assert "formal_structural_candidate_loss" in reasons


def test_j_substantial_cpu_cache_miss_returns_gpu_required():
    status, reasons = determine_readiness_status(
        test_task_count=90,
        checkout_ready_count=90,
        graph_ready_count=90,
        formal_structure_loss_count=0,
        dense_valid_count=89,
        classifications=[
            {
                "instance_id": "task",
                "classification": "A_ORDINARY_MISSING_CACHE",
                "rows_requiring_new_encoding": 1000,
            }
        ],
        rows_to_encode=1000,
        cuda_available=False,
    )
    assert status == "GPU_REQUIRED"
    assert reasons == ["substantial_dense_cache_materialization_requires_gpu"]


def test_k_manifest_records_access_without_metrics():
    manifest = _manifest()
    validate_readiness_manifest(manifest)
    assert manifest["test90_accessed"] is True
    assert manifest["test90_metrics_computed"] is False
    assert manifest["test90_gold_ranks_computed"] is False


def test_l_final_method_fingerprint_is_unchanged():
    verification = verify_final_freeze()
    assert verification.commit == FINAL_GIT_COMMIT
    assert FINAL_GIT_TAG in verification.tags_at_head
    assert verification.fingerprint == FINAL_METHOD_FINGERPRINT
