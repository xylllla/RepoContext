from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
import pytest

from repo_context.evaluation.phase7c2 import (
    FROZEN_DESIGN_SHA256,
    FROZEN_EVIDENCE_SHA256,
    FROZEN_GRAPH_STATS_SHA256,
    FROZEN_GRID,
    FROZEN_SPEC_SHA256,
    PRE_METRIC_COMMIT,
    audit_shared_task_inputs,
    build_selection_manifest,
    compare_repeat_result,
    load_phase7c2_dev30,
    reconcile_cross_platform_symlink_cache,
    select_grid_winner,
    validate_frozen_grid,
)


def _grid_results() -> list[dict]:
    return [
        {
            **config.to_dict(),
            "aggregate": {
                "file": {
                    "FileMRR@5": 0.5,
                    "FileHit@5": 0.6,
                    "FileRecall@5": 0.55,
                },
                "symbol_complete": {
                    "SymbolMRR@5": 0.4,
                    "SymbolHit@5": 0.5,
                    "SymbolRecall@5": 0.45,
                },
                "difficulty_groups": {},
            },
            "tasks": [
                {
                    "instance_id": "task",
                    "graph_signature_sha256": "graph",
                    "stage_one_reference": {
                        "stage_one_fingerprint_sha256": "stage-one"
                    },
                    "retrieved": [
                        {
                            "file": "a.py",
                            "symbol": "foo",
                            "chunk_type": "function",
                            "start_line": 1,
                            "end_line": 2,
                        }
                    ],
                }
            ],
        }
        for config in FROZEN_GRID
    ]


def _set_metric(results: list[dict], config_id: str, section: str, metric: str, value: float) -> None:
    next(result for result in results if result["config_id"] == config_id)["aggregate"][section][metric] = value


def test_exact_eight_frozen_configurations():
    assert [config.config_id for config in FROZEN_GRID] == [f"G{i}" for i in range(1, 9)]
    assert [config.parameters.to_dict() for config in FROZEN_GRID] == [
        {"K_seed": 10, "lambda_struct": 0.25, "lambda_role": 0.1},
        {"K_seed": 10, "lambda_struct": 0.25, "lambda_role": 0.2},
        {"K_seed": 10, "lambda_struct": 0.5, "lambda_role": 0.1},
        {"K_seed": 10, "lambda_struct": 0.5, "lambda_role": 0.2},
        {"K_seed": 20, "lambda_struct": 0.25, "lambda_role": 0.1},
        {"K_seed": 20, "lambda_struct": 0.25, "lambda_role": 0.2},
        {"K_seed": 20, "lambda_struct": 0.5, "lambda_role": 0.1},
        {"K_seed": 20, "lambda_struct": 0.5, "lambda_role": 0.2},
    ]


def test_all_configs_reuse_same_stage_one_ranking():
    audit = audit_shared_task_inputs(_grid_results())
    assert audit["status"] == "PASS"
    assert audit["stage_one_builds_per_task"] == 1


def test_all_configs_reuse_same_graph_signature():
    audit = audit_shared_task_inputs(_grid_results())
    assert audit["status"] == "PASS"
    assert audit["graph_builds_per_task"] == 1


def test_selection_is_file_mrr_first():
    results = _grid_results()
    _set_metric(results, "G8", "file", "FileMRR@5", 0.6)
    _set_metric(results, "G1", "file", "FileHit@5", 1.0)
    assert select_grid_winner(results)["selected_configuration_id"] == "G8"


def test_file_hit5_breaks_file_mrr_tie():
    results = _grid_results()
    _set_metric(results, "G7", "file", "FileHit@5", 0.7)
    assert select_grid_winner(results)["selected_configuration_id"] == "G7"


def test_file_recall5_breaks_file_hit5_tie():
    results = _grid_results()
    for config_id in ("G6", "G7"):
        _set_metric(results, config_id, "file", "FileHit@5", 0.7)
    _set_metric(results, "G7", "file", "FileRecall@5", 0.65)
    assert select_grid_winner(results)["selected_configuration_id"] == "G7"


def test_complete_only_symbol_metrics_break_remaining_tie():
    results = _grid_results()
    _set_metric(results, "G6", "symbol_complete", "SymbolMRR@5", 0.6)
    results[0]["aggregate"]["symbol_partial"] = {"SymbolMRR@5": 1.0}
    assert select_grid_winner(results)["selected_configuration_id"] == "G6"


def test_frozen_grid_order_is_final_tie_break():
    selection = select_grid_winner(_grid_results())
    assert selection["selected_configuration_id"] == "G1"
    assert selection["tie_breaking_path"][-1]["criterion"] == "earlier_frozen_grid_order"


def test_difficulty_slices_cannot_affect_selection():
    results = _grid_results()
    baseline = select_grid_winner(results)["selected_configuration_id"]
    results[-1]["aggregate"]["difficulty_groups"] = {"explicit_file_true": {"FileMRR@5": 1.0}}
    assert select_grid_winner(results)["selected_configuration_id"] == baseline


def test_ninth_configuration_is_rejected():
    with pytest.raises(ValueError, match="exactly the eight"):
        validate_frozen_grid((*FROZEN_GRID, FROZEN_GRID[0]))


def test_test90_input_is_rejected_before_loading(tmp_path: Path):
    test_path = tmp_path / "test.jsonl"
    with pytest.raises(ValueError, match="refuses Test90"):
        load_phase7c2_dev30(test_path)


def test_selection_manifest_records_frozen_hashes():
    results = _grid_results()
    selection = select_grid_winner(results)
    manifest = build_selection_manifest(
        grid_results=results,
        selection=selection,
        preflight={
            "design_sha256": FROZEN_DESIGN_SHA256,
            "spec_sha256": FROZEN_SPEC_SHA256,
            "phase7a_evidence_manifest_sha256": FROZEN_EVIDENCE_SHA256,
            "phase7c1_graph_stats_sha256": FROZEN_GRAPH_STATS_SHA256,
            "git_commit": PRE_METRIC_COMMIT,
        },
        stage_one_audit={"status": "PASS"},
        graph_audit={"status": "PASS"},
        hybrid_audit={"status": "PASS"},
        reproducibility={"status": "PASS"},
    )
    assert manifest["frozen_design_sha256"] == FROZEN_DESIGN_SHA256
    assert manifest["frozen_spec_sha256"] == FROZEN_SPEC_SHA256
    assert manifest["phase7a_evidence_manifest_sha256"] == FROZEN_EVIDENCE_SHA256
    assert manifest["phase7c1_graph_stats_sha256"] == FROZEN_GRAPH_STATS_SHA256
    assert manifest["pre_metric_implementation_commit"] == PRE_METRIC_COMMIT
    assert manifest["test90_accessed"] is False
    assert manifest["ablations_executed"] is False


def test_repeated_run_is_deterministic():
    original = _grid_results()[0]
    repeated = copy.deepcopy(original)
    assert compare_repeat_result(original, repeated)["status"] == "PASS"


def test_cache_reconciliation_reuses_shared_rows_and_encodes_only_symlink_fallback(tmp_path: Path):
    from repo_context.evaluation.evaluator import EvaluationCase
    from repo_context.evaluation.metrics import candidate_fingerprint
    from repo_context.index import RepoIndex
    from repo_context.schema import CodeChunk

    class Backend:
        model_id = "model"
        model_revision = "revision"
        max_seq_length = 8
        device = "cpu"
        embedding_dimension = 2

        def encode_documents(self, texts, batch_size):
            assert texts == ["fallback"]
            return np.asarray([[3.0, 4.0]], dtype=np.float32)

    shared = CodeChunk(
        chunk_id="shared",
        file_path="pkg/a.py",
        chunk_type="function",
        symbol="foo",
        start_line=1,
        end_line=2,
        text="shared",
    )
    fallback = CodeChunk(
        chunk_id="fallback",
        file_path="tests/symlink/a.py",
        chunk_type="file",
        symbol="",
        start_line=1,
        end_line=1,
        text="fallback",
    )
    index = RepoIndex(repo_root=tmp_path, chunks=[shared, fallback])
    instance = type("Instance", (), {"instance_id": "task", "repo": "owner/repo"})()
    case = EvaluationCase(
        instance=instance,
        repo_path=tmp_path,
        candidates=index.chunks,
        index=index,
        candidate_fingerprint=candidate_fingerprint(index.chunks),
        candidate_file_coverage={},
        candidate_symbol_coverage={},
    )
    source = tmp_path / "source"
    source.mkdir()
    source_metadata = {
        "model_id": "model",
        "model_revision": "revision",
        "candidate_fingerprint": "old",
        "candidate_count": 2,
        "candidate_identities": [
            ["pkg/a.py", "foo", "function", 1, 2],
            ["tests/symlink/a.py", "old", "function", 1, 2],
        ],
        "document_fingerprint": "old-documents",
        "document_representation": "CodeChunk.text",
        "document_representation_version": "dense-code-v1",
        "max_seq_length": 8,
        "normalize_embeddings": True,
    }
    (source / "metadata.json").write_text(__import__("json").dumps(source_metadata), encoding="utf-8")
    np.save(source / "embeddings.npy", np.asarray([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32))

    record = reconcile_cross_platform_symlink_cache(
        case,
        Backend(),
        source_cache_path=source,
        target_cache_dir=tmp_path / "target",
        batch_size=2,
    )
    assert record["reused_frozen_embedding_rows"] == 1
    assert record["newly_encoded_embedding_rows"] == 1
    assert record["candidate_universe_changed"] is False
