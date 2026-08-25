from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from repo_context.dataset.schema import DatasetInstance, DifficultyMetadata
from repo_context.dense import DenseEmbeddingCache, DenseRetriever
from repo_context.evaluation.metrics import candidate_fingerprint
from repo_context.evaluation.phase8a import (
    EXPECTED_DENSE_MAX_SEQ_LENGTH,
    EXPECTED_DENSE_REVISION,
    EXPECTED_EMBEDDING_DIMENSION,
    dense_cache_metadata,
)
from repo_context.evaluation.phase8b import (
    FILE_METRICS,
    FINAL_METHOD_FINGERPRINT,
    OFFICIAL_METHODS,
    PRIMARY_METRICS,
    SYMBOL_METRICS,
    aggregate_method_results,
    audit_candidate_fairness,
    build_evaluation_manifest,
    build_method_summary,
    derive_complete_symbol_denominator,
    frozen_v1_configuration,
    publish_artifacts_atomically,
    validate_complete_campaign,
    validate_current_dense_cache,
    validate_evaluation_manifest,
    validate_frozen_v1_configuration,
    validate_official_methods,
    validate_task_result,
)
from repo_context.index import RepoIndex
from repo_context.retrievers import candidate_identity
from repo_context.schema import CodeChunk
from scripts.run_phase8b_test90 import _dense_cache_only_ranking


def test_a_exact_seven_official_methods_are_required():
    assert validate_official_methods(OFFICIAL_METHODS) == OFFICIAL_METHODS
    with pytest.raises(ValueError, match="exactly the seven"):
        validate_official_methods((*OFFICIAL_METHODS, "eighth_method"))


def test_b_test_ablation_method_is_rejected():
    methods = (*OFFICIAL_METHODS[:-1], "V1-import")
    with pytest.raises(ValueError, match="exactly the seven"):
        validate_official_methods(methods)


def test_c_repocontext_v1_configuration_is_exact_frozen_g8_full_v1():
    configuration = frozen_v1_configuration()
    validate_frozen_v1_configuration(configuration)
    assert configuration["configuration_id"] == "G8"
    assert configuration["variant"] == "V1"
    assert configuration["parameters"] == {
        "K_seed": 20,
        "lambda_struct": 0.5,
        "lambda_role": 0.2,
    }
    changed = deepcopy(configuration)
    changed["parameters"]["lambda_struct"] = 0.25
    with pytest.raises(ValueError, match="frozen G8"):
        validate_frozen_v1_configuration(changed)


def test_d_all_methods_must_share_candidate_fingerprint():
    rows = [_task_row(0)]
    rows[0]["methods"]["path"]["candidate_fingerprint"] = "different"
    with pytest.raises(ValueError, match="Candidate fairness"):
        audit_candidate_fairness(rows)


def test_e_dense_cache_must_be_exact_and_valid_before_ranking():
    validate_current_dense_cache(
        {
            "instance_id": "task-000",
            "cache_valid": True,
            "fingerprint_mismatch": False,
            "miss_classification": "VALID_EXACT_CACHE",
        }
    )
    with pytest.raises(ValueError, match="Dense cache gate failed"):
        validate_current_dense_cache(
            {
                "instance_id": "task-000",
                "cache_valid": False,
                "fingerprint_mismatch": False,
                "miss_classification": "A_ORDINARY_MISSING_CACHE",
            }
        )


def test_f_complete_symbol_denominator_is_derived_from_gold_status():
    instances = [
        _instance("a", "complete"),
        _instance("b", "partial"),
        _instance("c", "unavailable"),
        _instance("d", "complete"),
    ]
    assert derive_complete_symbol_denominator(instances) == 2


def test_g_partial_symbol_metrics_do_not_contaminate_primary_aggregate():
    complete = _task_row(0, symbol_status="complete", symbol_value=1.0)
    partial = _task_row(1, symbol_status="partial", symbol_value=0.0)
    results = aggregate_method_results(
        [complete, partial],
        {method: {"method_id": method} for method in OFFICIAL_METHODS},
    )
    for result in results:
        assert result["aggregate"]["symbol_complete"]["task_count"] == 1
        assert result["aggregate"]["symbol_complete"]["SymbolMRR@5"] == 1.0
        assert result["aggregate"]["symbol_partial"]["task_count"] == 1


def test_h_atomic_publication_rejects_incomplete_test90(tmp_path):
    rows = [_task_row(index) for index in range(89)]
    with pytest.raises(ValueError, match="complete ordered Test90"):
        publish_artifacts_atomically(
            tmp_path / "phase8b",
            final_payload={},
            method_results=[],
            method_summary={},
            per_task_results=rows,
            rank_changes=[],
            repository_slices={},
            difficulty_slices={},
            evaluation_manifest={},
            summary_markdown="",
        )
    assert not (tmp_path / "phase8b").exists()


def test_i_official_result_table_has_exact_required_metrics():
    summary = build_method_summary(_method_results())
    assert [row["Method"] for row in summary["primary_table"]] == list(OFFICIAL_METHODS)
    assert all(set(row) == {"Method", *PRIMARY_METRICS} for row in summary["primary_table"])


def test_j_method_cannot_be_marked_changed_after_test():
    manifest = _manifest()
    manifest["method_modified_after_test"] = True
    with pytest.raises(ValueError, match="frozen protocol"):
        validate_evaluation_manifest(manifest)


def test_k_test_results_cannot_trigger_parameter_selection():
    manifest = _manifest()
    manifest["selected_configuration_changed"] = True
    with pytest.raises(ValueError, match="frozen protocol"):
        validate_evaluation_manifest(manifest)


def test_l_evaluation_manifest_records_no_tuning():
    manifest = _manifest()
    assert manifest["test_results_used_for_tuning"] is False
    manifest["test_results_used_for_tuning"] = True
    with pytest.raises(ValueError, match="frozen protocol"):
        validate_evaluation_manifest(manifest)


def test_m_final_method_fingerprint_is_required():
    manifest = _manifest()
    assert manifest["final_method_fingerprint"] == FINAL_METHOD_FINGERPRINT
    manifest["final_method_fingerprint"] = "wrong"
    with pytest.raises(ValueError, match="frozen protocol"):
        validate_evaluation_manifest(manifest)


def test_atomic_publication_creates_only_the_nine_official_artifacts(tmp_path):
    rows = [_task_row(index) for index in range(90)]
    method_results = _method_results()
    method_summary = build_method_summary(method_results)
    manifest = _manifest()
    target = publish_artifacts_atomically(
        tmp_path / "phase8b",
        final_payload={"status": "official_test90_evaluation_complete"},
        method_results=method_results,
        method_summary=method_summary,
        per_task_results=rows,
        rank_changes=[{"instance_id": row["instance_id"]} for row in rows],
        repository_slices={"repositories": {}},
        difficulty_slices={"slices": {}},
        evaluation_manifest=manifest,
        summary_markdown="# Complete\n",
    )
    assert {path.name for path in target.iterdir()} == {
        "final_test_results.json",
        "final_test_results.jsonl",
        "method_summary.json",
        "per_task_results.jsonl",
        "hybrid_v1_rank_changes.jsonl",
        "repository_slices.json",
        "difficulty_slices.json",
        "evaluation_manifest.json",
        "summary.md",
    }


def test_complete_campaign_requires_frozen_ordered_membership():
    rows = [_task_row(index) for index in range(90)]
    expected = [row["instance_id"] for row in rows]
    validate_complete_campaign(rows, expected)
    swapped = [*expected]
    swapped[0], swapped[1] = swapped[1], swapped[0]
    with pytest.raises(ValueError, match="membership_match=False"):
        validate_complete_campaign(rows, swapped)


def test_task_checkpoint_remains_valid_after_sorted_json_round_trip():
    restored = json.loads(json.dumps(_task_row(0), sort_keys=True))
    validate_task_result(restored)


def test_cache_only_dense_ranking_matches_frozen_dense_retriever(tmp_path):
    chunks = [
        _chunk("src/b.py", "beta", 3),
        _chunk("src/a.py", "alpha", 1),
        _chunk("src/c.py", "gamma", 5),
    ]
    index = RepoIndex(Path("."), chunks)
    fingerprint = candidate_fingerprint(chunks)
    metadata = dense_cache_metadata(index, fingerprint)
    embeddings = np.zeros((3, EXPECTED_EMBEDDING_DIMENSION), dtype=np.float32)
    embeddings[0, 0] = 1.0
    embeddings[1, 1] = 1.0
    embeddings[2, 0] = 0.6
    embeddings[2, 1] = 0.8
    DenseEmbeddingCache(tmp_path).save(metadata, embeddings)
    backend = _FakeBackend()

    frozen = DenseRetriever(
        index,
        backend=backend,
        candidate_fingerprint=fingerprint,
        cache_dir=tmp_path,
        allow_cache_miss=False,
    ).retrieve("query", top_k=3)
    case = SimpleNamespace(
        index=index,
        candidates=chunks,
        candidate_fingerprint=fingerprint,
        instance=SimpleNamespace(instance_id="task", query="query"),
    )
    cache_only, diagnostics = _dense_cache_only_ranking(
        case,
        backend=backend,
        dense_cache_dir=tmp_path,
        top_k=3,
    )

    assert [candidate_identity(item.chunk) for item in cache_only] == [
        candidate_identity(item.chunk) for item in frozen
    ]
    assert [item.score for item in cache_only] == pytest.approx(
        [item.score for item in frozen]
    )
    assert diagnostics["candidate_documents_encoded"] is False


def _instance(instance_id: str, symbol_status: str) -> DatasetInstance:
    return DatasetInstance(
        schema_version="0.1",
        instance_id=instance_id,
        source="fixture",
        repo="owner/repo",
        base_commit="abc123",
        query="find the code",
        gold_edit_files=["src/code.py"],
        symbol_gold_status=symbol_status,
        difficulty=DifficultyMetadata(),
    )


def _chunk(file_path: str, symbol: str, start_line: int) -> CodeChunk:
    return CodeChunk(
        chunk_id=f"{file_path}:{symbol}:function:{start_line}:{start_line + 1}",
        file_path=file_path,
        chunk_type="function",
        symbol=symbol,
        start_line=start_line,
        end_line=start_line + 1,
        text=f"def {symbol}():\n    pass\n",
        metadata={},
    )


class _FakeBackend:
    model_id = "nomic-ai/CodeRankEmbed"
    model_revision = EXPECTED_DENSE_REVISION
    max_seq_length = EXPECTED_DENSE_MAX_SEQ_LENGTH
    embedding_dimension = EXPECTED_EMBEDDING_DIMENSION
    device = "cpu"

    def encode_query(self, texts: list[str], batch_size: int) -> np.ndarray:
        values = np.zeros((len(texts), EXPECTED_EMBEDDING_DIMENSION), dtype=np.float32)
        values[:, 0] = 1.0
        return values

    def encode_documents(self, texts: list[str], batch_size: int) -> np.ndarray:
        raise AssertionError("candidate documents must not be encoded")

    def count_tokens(self, text: str) -> int:
        return len(text.split())


def _task_row(
    index: int,
    *,
    symbol_status: str = "complete",
    symbol_value: float = 1.0,
) -> dict:
    file_metrics = {metric: 1.0 for metric in FILE_METRICS}
    symbol_metrics = {metric: symbol_value for metric in SYMBOL_METRICS}
    retrieved = [
        {
            "rank": rank,
            "file": f"src/file_{rank}.py",
            "symbol": f"function_{rank}",
            "chunk_type": "function",
            "start_line": rank,
            "end_line": rank + 1,
            "score": 1.0 / rank,
        }
        for rank in range(1, 6)
    ]
    methods = {}
    for method in OFFICIAL_METHODS:
        record = {
            "method": method,
            "candidate_count": 10,
            "candidate_fingerprint": f"fingerprint-{index:03d}",
            "candidate_file_coverage": {
                "gold_file_count": 1,
                "candidate_covered_gold_file_count": 1,
                "candidate_file_coverage": 1.0,
                "file_candidate_coverage_complete": True,
                "missing_gold_files": [],
            },
            "candidate_symbol_coverage": {
                "gold_symbol_count": 1,
                "candidate_covered_gold_symbol_count": 1,
                "candidate_symbol_coverage": 1.0,
                "symbol_candidate_coverage_complete": True,
                "missing_gold_symbols": [],
            },
            "retrieved": deepcopy(retrieved),
            "file_metrics": deepcopy(file_metrics),
            "gold_file_ranks": [{"file": "src/file_1.py", "rank": 1}],
            "symbol_metrics": deepcopy(symbol_metrics) if symbol_status == "complete" else {},
            "gold_complete_symbol_ranks": (
                [
                    {
                        "file": "src/file_1.py",
                        "symbol": "function_1",
                        "symbol_type": "function",
                        "rank": 1,
                    }
                ]
                if symbol_status == "complete"
                else None
            ),
            "graph_signature_sha256": "graph",
            "stage_one_fingerprint_sha256": "stage-one",
        }
        if symbol_status == "partial":
            record["partial_symbol_metrics"] = deepcopy(symbol_metrics)
        methods[method] = record
    return {
        "instance_id": f"task-{index:03d}",
        "repo": "owner/repo",
        "base_commit": f"commit-{index:03d}",
        "symbol_gold_status": symbol_status,
        "difficulty": {
            "explicit_file": False,
            "explicit_symbol": False,
            "multi_file": False,
            "level": None,
        },
        "gold_edit_files": ["src/file_1.py"],
        "gold_edit_symbols": [],
        "candidate_count": 10,
        "candidate_fingerprint": f"fingerprint-{index:03d}",
        "candidate_fingerprints_by_method": {
            method: f"fingerprint-{index:03d}" for method in OFFICIAL_METHODS
        },
        "dense_cache_gate": {"status": "PASS"},
        "graph_gate": {"status": "PASS", "graph_signature_sha256": "graph"},
        "methods": methods,
        "runtime_seconds": 0.1,
    }


def _method_results() -> list[dict]:
    results = []
    for offset, method in enumerate(OFFICIAL_METHODS):
        value = offset / 10.0
        results.append(
            {
                "method": method,
                "method_config": {"method_id": method},
                "aggregate": {
                    "file": {"task_count": 90, **{metric: value for metric in FILE_METRICS}},
                    "symbol_complete": {
                        "task_count": 61,
                        **{metric: value for metric in SYMBOL_METRICS},
                    },
                },
            }
        )
    return results


def _manifest() -> dict:
    return build_evaluation_manifest(
        evaluation_commit="evaluation-commit",
        complete_symbol_denominator=61,
        candidate_fairness={
            "status": "PASS",
            "candidate_fingerprint_mismatch_count": 0,
        },
        graph_gate_summary={"status": "PASS"},
        reproducibility={"status": "PASS"},
        dataset_identity={"test_sha256": "dataset"},
        phase7c4_identity={"final_method_fingerprint": FINAL_METHOD_FINGERPRINT},
        phase8a_gpu_identity={"status": "READY_FOR_PHASE_8B"},
    )
