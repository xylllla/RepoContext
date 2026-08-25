from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import uuid
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from repo_context.dataset.schema import DatasetInstance, normalize_repo_path
from repo_context.evaluation.metrics import (
    RetrievedChunk,
    aggregate_evaluation_records,
    compute_file_metrics,
    compute_symbol_metrics,
)
from repo_context.evaluation.phase7c2 import stage_one_fingerprint
from repo_context.evaluation.phase7c3 import SELECTED_PARAMETERS
from repo_context.evaluation.phase8a import CAMPAIGN, EXPECTED_TEST_TASK_COUNT
from repo_context.evaluation.phase8a_gpu import FINAL_METHOD_FINGERPRINT
from repo_context.retrievers import RetrievalResult, candidate_identity
from repo_context.structure_graph import STRUCTURAL_RELATIONS, StructuralGraph, graph_signature_sha256

PHASE = "8B"
STATUS_COMPLETE = "official_test90_evaluation_complete"
FINAL_METHOD_ID = "repocontext_v1"
FINAL_CONFIGURATION_ID = "G8"
FINAL_VARIANT = "V1"
TOP_K = 5
RANDOM_SEED = 42
PHASE8A_GPU_READY_TAG = "phase8a-gpu-ready"
PHASE8A_GPU_READY_COMMIT = "22d70b30ff530efc0a4cecad7e6d344052d40cf0"

OFFICIAL_METHODS = (
    "random",
    "path",
    "bm25",
    "dense_coderank",
    "hybrid_rrf",
    "structure",
    "repocontext_v1",
)

FILE_METRICS = (
    "FileHit@1",
    "FileHit@3",
    "FileHit@5",
    "FileRecall@1",
    "FileRecall@3",
    "FileRecall@5",
    "FileMRR@5",
)
SYMBOL_METRICS = (
    "SymbolHit@1",
    "SymbolHit@3",
    "SymbolHit@5",
    "SymbolRecall@1",
    "SymbolRecall@3",
    "SymbolRecall@5",
    "SymbolMRR@5",
)
PRIMARY_METRICS = FILE_METRICS + SYMBOL_METRICS
RESULT_ARTIFACTS = (
    "final_test_results.json",
    "final_test_results.jsonl",
    "method_summary.json",
    "per_task_results.jsonl",
    "hybrid_v1_rank_changes.jsonl",
    "repository_slices.json",
    "difficulty_slices.json",
    "evaluation_manifest.json",
    "summary.md",
)


def validate_official_methods(methods: Iterable[str]) -> tuple[str, ...]:
    observed = tuple(methods)
    if observed != OFFICIAL_METHODS:
        raise ValueError(
            "Phase 8B requires exactly the seven frozen methods in protocol order: "
            f"{list(OFFICIAL_METHODS)}; observed={list(observed)}"
        )
    return observed


def validate_official_method_mapping(methods: Mapping[str, Any]) -> None:
    observed = set(methods)
    expected = set(OFFICIAL_METHODS)
    if len(methods) != len(OFFICIAL_METHODS) or observed != expected:
        raise ValueError(
            "Phase 8B method mapping must contain exactly the seven frozen methods: "
            f"missing={sorted(expected - observed)} extra={sorted(observed - expected)}"
        )


def frozen_v1_configuration() -> dict[str, Any]:
    return {
        "configuration_id": FINAL_CONFIGURATION_ID,
        "method_id": FINAL_METHOD_ID,
        "variant": FINAL_VARIANT,
        "full_v1": True,
        "parameters": SELECTED_PARAMETERS.to_dict(),
        "relations": list(STRUCTURAL_RELATIONS),
        "structural_denominator": 5,
        "hop_count": 1,
        "stage_one": {
            "method_id": "hybrid_rrf",
            "components": ["bm25", "dense_coderank"],
            "rrf_k": 60,
            "source_depth": 100,
        },
    }


def validate_frozen_v1_configuration(configuration: Mapping[str, Any]) -> None:
    expected = frozen_v1_configuration()
    observed = {
        "configuration_id": configuration.get("configuration_id"),
        "method_id": configuration.get("method_id"),
        "variant": configuration.get("variant"),
        "full_v1": configuration.get("full_v1"),
        "parameters": configuration.get("parameters"),
        "relations": configuration.get("relations"),
        "structural_denominator": configuration.get("structural_denominator"),
        "hop_count": configuration.get("hop_count"),
        "stage_one": configuration.get("stage_one"),
    }
    if observed != expected:
        raise ValueError(f"RepoContext-v1 is not frozen G8/full V1: {observed} != {expected}")


def verify_phase8a_gpu_gate(
    manifest: Mapping[str, Any],
    audit: Mapping[str, Any],
    expected_instance_ids: Sequence[str],
) -> dict[str, Any]:
    audit_records = list(audit.get("records", []))
    audit_ids = [str(record.get("instance_id")) for record in audit_records]
    checks = {
        "manifest_phase": ("8A-GPU", manifest.get("phase")),
        "manifest_campaign": (CAMPAIGN, manifest.get("campaign")),
        "manifest_status": ("READY_FOR_PHASE_8B", manifest.get("status")),
        "manifest_task_count": (EXPECTED_TEST_TASK_COUNT, manifest.get("test_task_count")),
        "manifest_dense_valid": (EXPECTED_TEST_TASK_COUNT, manifest.get("final_dense_valid_count")),
        "manifest_fingerprint_mismatch": (0, manifest.get("candidate_fingerprint_mismatch_count")),
        "manifest_method_fingerprint": (
            FINAL_METHOD_FINGERPRINT,
            manifest.get("final_method_fingerprint"),
        ),
        "manifest_metrics_absent": (False, manifest.get("test90_metrics_computed")),
        "manifest_ranking_absent": (False, manifest.get("retrieval_ranking_executed")),
        "audit_task_count": (EXPECTED_TEST_TASK_COUNT, audit.get("task_count")),
        "audit_valid": (EXPECTED_TEST_TASK_COUNT, audit.get("valid_cache_count")),
        "audit_missing": (0, audit.get("missing_cache_count")),
        "audit_invalid": (0, audit.get("invalid_cache_count")),
        "audit_fingerprint_mismatch": (
            0,
            audit.get("candidate_fingerprint_mismatch_count"),
        ),
        "audit_membership": (list(expected_instance_ids), audit_ids),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    invalid_records = [
        record.get("instance_id")
        for record in audit_records
        if record.get("cache_valid") is not True
        or record.get("candidate_fingerprint_match") is not True
        or record.get("miss_classification") != "VALID_EXACT_CACHE"
    ]
    if invalid_records:
        mismatches["invalid_audit_records"] = invalid_records
    if mismatches:
        raise ValueError(f"Phase 8A-GPU readiness gate failed: {mismatches}")
    return {
        "status": "PASS",
        "dense_cache_valid_count": EXPECTED_TEST_TASK_COUNT,
        "missing_count": 0,
        "invalid_count": 0,
        "candidate_fingerprint_mismatch_count": 0,
    }


def validate_current_dense_cache(record: Mapping[str, Any]) -> None:
    checks = {
        "cache_valid": (True, record.get("cache_valid")),
        "fingerprint_mismatch": (False, record.get("fingerprint_mismatch")),
        "classification": ("VALID_EXACT_CACHE", record.get("miss_classification")),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    if mismatches:
        raise ValueError(
            f"Dense cache gate failed for {record.get('instance_id')}: {mismatches}"
        )


def validate_graph_gate(graph: StructuralGraph, candidate_count: int) -> dict[str, Any]:
    validation = graph.validate()
    call_edges = set(graph.iter_edges("call"))
    reverse_edges = set(graph.iter_edges("reverse_call"))
    reverse_exact = reverse_edges == {(target, source) for source, target in call_edges}
    checks = {
        "node_count": (candidate_count, len(graph.nodes)),
        "validation_ok": (True, validation.ok),
        "invalid_edge_count": (0, validation.invalid_edge_count),
        "self_loop_count": (0, validation.self_loop_count),
        "reverse_call_exact_inverse": (True, reverse_exact),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    if mismatches:
        raise ValueError(f"Structural graph gate failed: {mismatches}")
    return {
        "status": "PASS",
        "node_count": len(graph.nodes),
        "invalid_edge_count": 0,
        "self_loop_count": 0,
        "reverse_call_exact_inverse": True,
        "graph_signature_sha256": graph_signature_sha256(graph),
    }


def evaluate_method_ranking(
    case: Any,
    method: str,
    results: Sequence[RetrievalResult],
    *,
    graph_signature: str,
    stage_one_fingerprint_sha256: str,
    diagnostics: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    top_results = list(results[:TOP_K])
    retrieved = [_retrieved_chunk(result) for result in top_results]
    record: dict[str, Any] = {
        "method": method,
        "candidate_count": len(case.candidates),
        "candidate_fingerprint": case.candidate_fingerprint,
        "candidate_file_coverage": case.candidate_file_coverage,
        "candidate_symbol_coverage": case.candidate_symbol_coverage,
        "retrieved": [
            _retrieval_record(rank, result)
            for rank, result in enumerate(top_results, start=1)
        ],
        "file_metrics": compute_file_metrics(retrieved, case.instance.gold_edit_files),
        "gold_file_ranks": _gold_file_ranks(top_results, case.instance.gold_edit_files),
        "symbol_metrics": {},
        "gold_complete_symbol_ranks": None,
        "graph_signature_sha256": graph_signature,
        "stage_one_fingerprint_sha256": stage_one_fingerprint_sha256,
    }
    if diagnostics:
        record["diagnostics"] = dict(diagnostics)
    if case.instance.symbol_gold_status == "complete":
        record["symbol_metrics"] = compute_symbol_metrics(
            retrieved,
            case.instance.gold_edit_symbols,
        )
        record["gold_complete_symbol_ranks"] = _gold_symbol_ranks(
            top_results,
            case.instance.gold_edit_symbols,
        )
    elif case.instance.symbol_gold_status == "partial":
        record["partial_symbol_metrics"] = compute_symbol_metrics(
            retrieved,
            case.instance.gold_edit_symbols,
        )
    return record


def build_task_result(
    instance: DatasetInstance,
    method_records: Mapping[str, Mapping[str, Any]],
    *,
    dense_cache_gate: Mapping[str, Any],
    graph_gate: Mapping[str, Any],
    runtime_seconds: float,
) -> dict[str, Any]:
    validate_official_method_mapping(method_records)
    fingerprints = {
        method: record.get("candidate_fingerprint")
        for method, record in method_records.items()
    }
    if len(set(fingerprints.values())) != 1:
        raise ValueError(f"Candidate fingerprint fairness violation: {fingerprints}")
    counts = {method: record.get("candidate_count") for method, record in method_records.items()}
    if len(set(counts.values())) != 1:
        raise ValueError(f"Candidate count fairness violation: {counts}")
    return {
        "instance_id": instance.instance_id,
        "repo": instance.repo,
        "base_commit": instance.base_commit,
        "symbol_gold_status": instance.symbol_gold_status,
        "difficulty": instance.difficulty.to_dict(),
        "gold_edit_files": list(instance.gold_edit_files),
        "gold_edit_symbols": [symbol.to_dict() for symbol in instance.gold_edit_symbols],
        "candidate_count": next(iter(counts.values())),
        "candidate_fingerprint": next(iter(fingerprints.values())),
        "candidate_fingerprints_by_method": fingerprints,
        "dense_cache_gate": dict(dense_cache_gate),
        "graph_gate": dict(graph_gate),
        "methods": {method: dict(record) for method, record in method_records.items()},
        "runtime_seconds": float(runtime_seconds),
    }


def validate_task_result(row: Mapping[str, Any]) -> None:
    methods = row.get("methods")
    if not isinstance(methods, Mapping):
        raise ValueError(f"Task result lacks method records: {row.get('instance_id')}")
    validate_official_method_mapping(methods)
    expected_fingerprint = row.get("candidate_fingerprint")
    expected_count = row.get("candidate_count")
    for method, record in methods.items():
        if record.get("candidate_fingerprint") != expected_fingerprint:
            raise ValueError(f"Candidate fingerprint mismatch for {row.get('instance_id')} {method}")
        if record.get("candidate_count") != expected_count:
            raise ValueError(f"Candidate count mismatch for {row.get('instance_id')} {method}")
        if len(record.get("retrieved", [])) != TOP_K:
            raise ValueError(f"Top-{TOP_K} result missing for {row.get('instance_id')} {method}")
        if set(record.get("file_metrics", {})) != set(FILE_METRICS):
            raise ValueError(f"File metric contract mismatch for {row.get('instance_id')} {method}")
        if row.get("symbol_gold_status") == "complete":
            if set(record.get("symbol_metrics", {})) != set(SYMBOL_METRICS):
                raise ValueError(
                    f"Complete-symbol metric contract mismatch for {row.get('instance_id')} {method}"
                )


def validate_complete_campaign(
    rows: Sequence[Mapping[str, Any]],
    expected_instance_ids: Sequence[str],
) -> None:
    observed_ids = [str(row.get("instance_id")) for row in rows]
    if len(rows) != EXPECTED_TEST_TASK_COUNT or observed_ids != list(expected_instance_ids):
        raise ValueError(
            "Atomic publication requires the complete ordered Test90 campaign: "
            f"rows={len(rows)} membership_match={observed_ids == list(expected_instance_ids)}"
        )
    for row in rows:
        validate_task_result(row)


def derive_complete_symbol_denominator(instances: Iterable[DatasetInstance]) -> int:
    return sum(instance.symbol_gold_status == "complete" for instance in instances)


def aggregate_method_results(
    rows: Sequence[Mapping[str, Any]],
    method_configs: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    validate_official_methods(method_configs.keys())
    results: list[dict[str, Any]] = []
    for method in OFFICIAL_METHODS:
        records = []
        for row in rows:
            method_record = dict(row["methods"][method])
            method_record.update(
                {
                    "instance_id": row["instance_id"],
                    "repo": row["repo"],
                    "base_commit": row["base_commit"],
                    "symbol_gold_status": row["symbol_gold_status"],
                    "difficulty": row["difficulty"],
                    "gold_edit_files": row["gold_edit_files"],
                    "gold_edit_symbols": row["gold_edit_symbols"],
                }
            )
            records.append(method_record)
        results.append(
            {
                "method": method,
                "method_config": dict(method_configs[method]),
                "top_k": TOP_K,
                "aggregate": aggregate_evaluation_records(records),
            }
        )
    return results


def build_method_summary(method_results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_method = {str(result["method"]): result for result in method_results}
    validate_official_methods(by_method.keys())
    table: list[dict[str, Any]] = []
    for method in OFFICIAL_METHODS:
        aggregate = by_method[method]["aggregate"]
        row: dict[str, Any] = {"Method": method}
        row.update({metric: aggregate["file"][metric] for metric in FILE_METRICS})
        row.update(
            {metric: aggregate["symbol_complete"][metric] for metric in SYMBOL_METRICS}
        )
        if set(row) != {"Method", *PRIMARY_METRICS}:
            raise ValueError(f"Official metric table contract failed for {method}")
        table.append(row)
    deltas = {
        baseline: _metric_delta(by_method[FINAL_METHOD_ID], by_method[baseline])
        for baseline in ("hybrid_rrf", "bm25", "dense_coderank")
    }
    return {
        "phase": PHASE,
        "file_denominator": by_method[FINAL_METHOD_ID]["aggregate"]["file"]["task_count"],
        "complete_symbol_denominator": by_method[FINAL_METHOD_ID]["aggregate"][
            "symbol_complete"
        ]["task_count"],
        "methods": list(OFFICIAL_METHODS),
        "primary_table": table,
        "repocontext_v1_deltas": deltas,
    }


def validate_primary_table(summary: Mapping[str, Any]) -> None:
    rows = list(summary.get("primary_table", []))
    if [row.get("Method") for row in rows] != list(OFFICIAL_METHODS):
        raise ValueError("Official result table does not contain the exact seven methods")
    expected = {"Method", *PRIMARY_METRICS}
    if any(set(row) != expected for row in rows):
        raise ValueError("Official result table metric columns differ from the frozen protocol")


def audit_candidate_fairness(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    mismatches: list[str] = []
    coverage_mismatches: list[str] = []
    for row in rows:
        methods = row["methods"]
        fingerprints = {methods[method]["candidate_fingerprint"] for method in OFFICIAL_METHODS}
        counts = {methods[method]["candidate_count"] for method in OFFICIAL_METHODS}
        if len(fingerprints) != 1 or len(counts) != 1:
            mismatches.append(str(row["instance_id"]))
        file_coverage = {
            json.dumps(methods[method]["candidate_file_coverage"], sort_keys=True)
            for method in OFFICIAL_METHODS
        }
        symbol_coverage = {
            json.dumps(methods[method]["candidate_symbol_coverage"], sort_keys=True)
            for method in OFFICIAL_METHODS
        }
        if len(file_coverage) != 1 or len(symbol_coverage) != 1:
            coverage_mismatches.append(str(row["instance_id"]))
    if mismatches or coverage_mismatches:
        raise ValueError(
            "Candidate fairness failed: "
            f"fingerprint={mismatches} coverage={coverage_mismatches}"
        )
    return {
        "status": "PASS",
        "task_count": len(rows),
        "candidate_fingerprint_agreement_count": len(rows),
        "candidate_fingerprint_mismatch_count": 0,
        "candidate_coverage_agreement_count": len(rows),
        "candidate_coverage_mismatch_count": 0,
    }


def build_repository_slices(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["repo"])].append(row)
    return {
        "phase": PHASE,
        "descriptive_only": True,
        "repositories": {
            repo: _slice_payload(items)
            for repo, items in sorted(grouped.items())
        },
    }


def build_difficulty_slices(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    slices: dict[str, Any] = {}
    for field in ("explicit_file", "explicit_symbol", "multi_file"):
        for value in (True, False):
            name = f"{field}_{str(value).lower()}"
            selected = [
                row for row in rows if bool(row.get("difficulty", {}).get(field, False)) is value
            ]
            slices[name] = _slice_payload(selected)
    return {"phase": PHASE, "descriptive_only": True, "slices": slices}


def build_rank_changes(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for row in rows:
        hybrid = row["methods"]["hybrid_rrf"]
        v1 = row["methods"][FINAL_METHOD_ID]
        hybrid_file = _best_rank(hybrid["gold_file_ranks"])
        v1_file = _best_rank(v1["gold_file_ranks"])
        item: dict[str, Any] = {
            "instance_id": row["instance_id"],
            "repo": row["repo"],
            "hybrid_best_gold_file_rank": hybrid_file,
            "repocontext_v1_best_gold_file_rank": v1_file,
            "file_rank_change": _rank_change(hybrid_file, v1_file),
            "hybrid_miss5_to_v1_hit5": hybrid_file is None and v1_file is not None,
            "hybrid_hit5_to_v1_miss5": hybrid_file is not None and v1_file is None,
            "symbol_gold_status": row["symbol_gold_status"],
        }
        if row["symbol_gold_status"] == "complete":
            hybrid_symbol = _best_rank(hybrid["gold_complete_symbol_ranks"])
            v1_symbol = _best_rank(v1["gold_complete_symbol_ranks"])
            item.update(
                {
                    "hybrid_best_gold_symbol_rank": hybrid_symbol,
                    "repocontext_v1_best_gold_symbol_rank": v1_symbol,
                    "symbol_rank_change": _rank_change(hybrid_symbol, v1_symbol),
                    "hybrid_symbol_miss5_to_v1_hit5": (
                        hybrid_symbol is None and v1_symbol is not None
                    ),
                    "hybrid_symbol_hit5_to_v1_miss5": (
                        hybrid_symbol is not None and v1_symbol is None
                    ),
                }
            )
        changes.append(item)
    return changes


def select_reproducibility_subset(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    ordered = sorted(rows, key=lambda row: (int(row["candidate_count"]), row["instance_id"]))
    if len(ordered) < 3:
        raise ValueError("Reproducibility subset requires at least three tasks")
    selected = [ordered[0], ordered[len(ordered) // 2], ordered[-1]]
    return [str(row["instance_id"]) for row in selected]


def compare_reproduction(
    official_rows: Sequence[Mapping[str, Any]],
    repeated_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    official = {str(row["instance_id"]): row for row in official_rows}
    repeated = {str(row["instance_id"]): row for row in repeated_rows}
    fingerprint_mismatches: list[str] = []
    graph_mismatches: list[str] = []
    ranking_mismatches: list[dict[str, str]] = []
    for instance_id, repeat in repeated.items():
        original = official.get(instance_id)
        if original is None or repeat.get("candidate_fingerprint") != original.get(
            "candidate_fingerprint"
        ):
            fingerprint_mismatches.append(instance_id)
            continue
        if repeat.get("graph_gate", {}).get("graph_signature_sha256") != original.get(
            "graph_gate", {}
        ).get("graph_signature_sha256"):
            graph_mismatches.append(instance_id)
        for method in OFFICIAL_METHODS:
            if _retrieved_identities(repeat["methods"][method]["retrieved"]) != _retrieved_identities(
                original["methods"][method]["retrieved"]
            ):
                ranking_mismatches.append({"instance_id": instance_id, "method": method})
    status = (
        "PASS"
        if not fingerprint_mismatches and not graph_mismatches and not ranking_mismatches
        else "BLOCKED_REPRODUCIBILITY"
    )
    return {
        "status": status,
        "checked_instance_ids": list(repeated),
        "candidate_fingerprint_mismatch_instance_ids": fingerprint_mismatches,
        "graph_signature_mismatch_instance_ids": graph_mismatches,
        "ordered_top5_identity_mismatches": ranking_mismatches,
    }


def build_evaluation_manifest(
    *,
    evaluation_commit: str,
    complete_symbol_denominator: int,
    candidate_fairness: Mapping[str, Any],
    graph_gate_summary: Mapping[str, Any],
    reproducibility: Mapping[str, Any],
    dataset_identity: Mapping[str, Any],
    phase7c4_identity: Mapping[str, Any],
    phase8a_gpu_identity: Mapping[str, Any],
) -> dict[str, Any]:
    manifest = {
        "phase": PHASE,
        "campaign": CAMPAIGN,
        "status": STATUS_COMPLETE,
        "official_test_task_count": EXPECTED_TEST_TASK_COUNT,
        "file_denominator": EXPECTED_TEST_TASK_COUNT,
        "complete_symbol_denominator": complete_symbol_denominator,
        "methods_evaluated": list(OFFICIAL_METHODS),
        "final_method_id": FINAL_METHOD_ID,
        "final_method_configuration": frozen_v1_configuration(),
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "evaluation_commit": evaluation_commit,
        "candidate_fairness": dict(candidate_fairness),
        "candidate_fingerprint_mismatch_count": 0,
        "dense_cache_valid_count": EXPECTED_TEST_TASK_COUNT,
        "dense_cache_missing_count": 0,
        "dense_cache_invalid_count": 0,
        "graph_gate": dict(graph_gate_summary),
        "reproducibility": dict(reproducibility),
        "dataset_frozen_sha_identity": dict(dataset_identity),
        "phase7c4_final_freeze_identity": dict(phase7c4_identity),
        "phase8a_gpu_readiness_identity": dict(phase8a_gpu_identity),
        "test_results_used_for_tuning": False,
        "method_modified_after_test": False,
        "selected_configuration_changed": False,
        "v2_initiated_after_test": False,
        "relations_changed_after_test": False,
        "grid_expanded_after_test": False,
    }
    validate_evaluation_manifest(manifest)
    return manifest


def validate_evaluation_manifest(manifest: Mapping[str, Any]) -> None:
    checks = {
        "phase": (PHASE, manifest.get("phase")),
        "campaign": (CAMPAIGN, manifest.get("campaign")),
        "status": (STATUS_COMPLETE, manifest.get("status")),
        "task_count": (EXPECTED_TEST_TASK_COUNT, manifest.get("official_test_task_count")),
        "methods": (list(OFFICIAL_METHODS), manifest.get("methods_evaluated")),
        "method_id": (FINAL_METHOD_ID, manifest.get("final_method_id")),
        "fingerprint": (FINAL_METHOD_FINGERPRINT, manifest.get("final_method_fingerprint")),
        "candidate_mismatch": (0, manifest.get("candidate_fingerprint_mismatch_count")),
        "dense_valid": (EXPECTED_TEST_TASK_COUNT, manifest.get("dense_cache_valid_count")),
        "dense_missing": (0, manifest.get("dense_cache_missing_count")),
        "dense_invalid": (0, manifest.get("dense_cache_invalid_count")),
    }
    for key in (
        "test_results_used_for_tuning",
        "method_modified_after_test",
        "selected_configuration_changed",
        "v2_initiated_after_test",
        "relations_changed_after_test",
        "grid_expanded_after_test",
    ):
        checks[key] = (False, manifest.get(key))
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    if mismatches:
        raise ValueError(f"Phase 8B evaluation manifest violates the frozen protocol: {mismatches}")
    validate_frozen_v1_configuration(manifest.get("final_method_configuration", {}))
    if manifest.get("reproducibility", {}).get("status") != "PASS":
        raise ValueError("Phase 8B cannot publish with a failed reproducibility check")


def build_final_payload(
    method_results: Sequence[Mapping[str, Any]],
    method_summary: Mapping[str, Any],
    candidate_fairness: Mapping[str, Any],
    reproducibility: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "phase": PHASE,
        "campaign": CAMPAIGN,
        "status": STATUS_COMPLETE,
        "official_test_task_count": EXPECTED_TEST_TASK_COUNT,
        "methods": [
            {
                "method": result["method"],
                "aggregate": result["aggregate"],
                "method_config": result["method_config"],
            }
            for result in method_results
        ],
        "method_summary": dict(method_summary),
        "candidate_fairness": dict(candidate_fairness),
        "reproducibility": dict(reproducibility),
    }


def publish_artifacts_atomically(
    output_dir: str | Path,
    *,
    final_payload: Mapping[str, Any],
    method_results: Sequence[Mapping[str, Any]],
    method_summary: Mapping[str, Any],
    per_task_results: Sequence[Mapping[str, Any]],
    rank_changes: Sequence[Mapping[str, Any]],
    repository_slices: Mapping[str, Any],
    difficulty_slices: Mapping[str, Any],
    evaluation_manifest: Mapping[str, Any],
    summary_markdown: str,
) -> Path:
    validate_complete_campaign(
        per_task_results,
        [str(row["instance_id"]) for row in per_task_results],
    )
    validate_primary_table(method_summary)
    validate_evaluation_manifest(evaluation_manifest)
    target = Path(output_dir)
    if target.exists():
        raise FileExistsError(f"Refusing to overwrite official Phase 8B results: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f".{target.name}.publish-{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        _write_json(staging / "final_test_results.json", final_payload)
        _write_jsonl(staging / "final_test_results.jsonl", method_results)
        _write_json(staging / "method_summary.json", method_summary)
        _write_jsonl(staging / "per_task_results.jsonl", per_task_results)
        _write_jsonl(staging / "hybrid_v1_rank_changes.jsonl", rank_changes)
        _write_json(staging / "repository_slices.json", repository_slices)
        _write_json(staging / "difficulty_slices.json", difficulty_slices)
        _write_json(staging / "evaluation_manifest.json", evaluation_manifest)
        _write_text(staging / "summary.md", summary_markdown)
        observed = tuple(path.name for path in sorted(staging.iterdir()))
        if set(observed) != set(RESULT_ARTIFACTS):
            raise ValueError(f"Phase 8B publication artifact set is incomplete: {observed}")
        os.replace(staging, target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target


def render_summary(
    method_summary: Mapping[str, Any],
    rank_changes: Sequence[Mapping[str, Any]],
    reproducibility: Mapping[str, Any],
) -> str:
    table = method_summary["primary_table"]
    file_columns = ("Method", *FILE_METRICS)
    symbol_columns = ("Method", *SYMBOL_METRICS)
    lines = [
        "# Phase 8B Official Locked Test90 Evaluation",
        "",
        f"- Status: **{STATUS_COMPLETE}**",
        f"- File denominator: {method_summary['file_denominator']}",
        f"- Complete-symbol denominator: {method_summary['complete_symbol_denominator']}",
        f"- Reproducibility: {reproducibility['status']}",
        "- Test results used for tuning: false",
        "",
        "## File Metrics",
        "",
        _markdown_table(table, file_columns),
        "",
        "## Complete-Symbol Metrics",
        "",
        _markdown_table(table, symbol_columns),
        "",
        "## RepoContext-v1 Deltas",
        "",
    ]
    for baseline, delta in method_summary["repocontext_v1_deltas"].items():
        lines.append(f"- RepoContext-v1 - {baseline}: `{json.dumps(delta, sort_keys=True)}`")
    counts = Counter(str(row["file_rank_change"]) for row in rank_changes)
    lines.extend(
        [
            "",
            "## Hybrid to RepoContext-v1 Rank Changes",
            "",
            f"- Improved: {counts['improved']}",
            f"- Unchanged: {counts['unchanged']}",
            f"- Worsened: {counts['worsened']}",
            "",
        ]
    )
    return "\n".join(lines)


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git_output(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


def _slice_payload(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "task_count": len(rows),
        "small_n": len(rows) < 5,
        "methods": {},
    }
    for method in ("hybrid_rrf", FINAL_METHOD_ID):
        records = []
        for row in rows:
            record = dict(row["methods"][method])
            record.update(
                {
                    "symbol_gold_status": row["symbol_gold_status"],
                    "gold_edit_files": row["gold_edit_files"],
                    "difficulty": row["difficulty"],
                }
            )
            records.append(record)
        aggregate = aggregate_evaluation_records(records)
        payload["methods"][method] = {
            "file": {
                key: aggregate["file"].get(key)
                for key in ("task_count", "FileMRR@5", "FileHit@5", "FileRecall@5")
            },
            "symbol_complete": {
                key: aggregate["symbol_complete"].get(key)
                for key in (
                    "task_count",
                    "SymbolMRR@5",
                    "SymbolHit@5",
                    "SymbolRecall@5",
                )
                if key == "task_count" or key in aggregate["symbol_complete"]
            },
        }
    return payload


def _metric_delta(
    selected: Mapping[str, Any],
    baseline: Mapping[str, Any],
) -> dict[str, dict[str, float]]:
    return {
        "file": {
            metric: float(selected["aggregate"]["file"][metric])
            - float(baseline["aggregate"]["file"][metric])
            for metric in FILE_METRICS
        },
        "symbol_complete": {
            metric: float(selected["aggregate"]["symbol_complete"][metric])
            - float(baseline["aggregate"]["symbol_complete"][metric])
            for metric in SYMBOL_METRICS
        },
    }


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
        record["explanation"] = dict(result.explanation)
    return record


def _gold_file_ranks(
    results: Sequence[RetrievalResult],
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
    results: Sequence[RetrievalResult],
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


def _best_rank(records: Sequence[Mapping[str, Any]] | None) -> int | None:
    values = [int(record["rank"]) for record in records or [] if record.get("rank") is not None]
    return min(values) if values else None


def _rank_change(before: int | None, after: int | None) -> str:
    before_value = before if before is not None else math.inf
    after_value = after if after is not None else math.inf
    if after_value < before_value:
        return "improved"
    if after_value > before_value:
        return "worsened"
    return "unchanged"


def _retrieved_identities(records: Sequence[Mapping[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            normalize_repo_path(str(record["file"])),
            str(record.get("symbol", "")),
            str(record["chunk_type"]),
            int(record["start_line"]),
            int(record["end_line"]),
        )
        for record in records
    ]


def _markdown_table(rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> str:
    header = "| " + " | ".join(columns) + " |"
    divider = "| " + " | ".join("---" for _ in columns) + " |"
    body = []
    for row in rows:
        values = []
        for column in columns:
            value = row[column]
            values.append(str(value) if column == "Method" else f"{float(value):.6f}")
        body.append("| " + " | ".join(values) + " |")
    return "\n".join([header, divider, *body])


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")
