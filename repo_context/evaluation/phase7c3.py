from __future__ import annotations

import hashlib
import json
import math
import statistics
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from repo_context.dataset.schema import DatasetInstance, load_dataset_instances_jsonl
from repo_context.evaluation.metrics import aggregate_evaluation_records
from repo_context.evaluation.phase7b import (
    STRUCTURAL_DENOMINATOR,
    STRUCTURAL_RELATIONS,
    frozen_ablation_semantics,
    sha256_file,
)
from repo_context.evaluation.phase7c2 import (
    EXPECTED_COMPLETE_SYMBOL_TASK_COUNT,
    EXPECTED_DEV_TASK_COUNT,
    FROZEN_DESIGN_SHA256,
    FROZEN_EVIDENCE_SHA256,
    FROZEN_GRAPH_STATS_SHA256,
    FROZEN_SPEC_SHA256,
    evaluate_ranking,
)
from repo_context.repocontext_v1 import (
    RepoContextV1Parameters,
    normalize_hybrid_seed,
    propagate_relation_supports,
)
from repo_context.retrievers import RetrievalResult, candidate_identity
from repo_context.structure_graph import StructuralGraph

PHASE = "7C.3"
PRE_ABLATION_COMMIT = "f7c1866a6caa7806287f75e83b21256a34b114db"
PRE_ABLATION_TAG = "repocontext-v1-dev-selected"
FROZEN_SELECTION_MANIFEST_SHA256 = (
    "840be6d885cac261b3615cc6f6384da5bce49185b1206c81aae6005b1d02f93f"
)
FROZEN_GRID_RESULTS_SHA256 = (
    "90b63e3feff5cb48a683a92e830f617d041a3953da4e94d5fc4290672119b35b"
)
SELECTED_CONFIGURATION_ID = "G8"
SELECTED_PARAMETERS = RepoContextV1Parameters(
    k_seed=20,
    lambda_struct=0.5,
    lambda_role=0.2,
)

PRIMARY_METRICS = {
    "file": (
        "FileHit@1",
        "FileHit@3",
        "FileHit@5",
        "FileRecall@1",
        "FileRecall@3",
        "FileRecall@5",
        "FileMRR@5",
    ),
    "symbol_complete": (
        "SymbolHit@1",
        "SymbolHit@3",
        "SymbolHit@5",
        "SymbolRecall@1",
        "SymbolRecall@3",
        "SymbolRecall@5",
        "SymbolMRR@5",
    ),
}

CONTRIBUTION_METRICS = {
    "file": ("FileMRR@5", "FileHit@5", "FileRecall@5"),
    "symbol_complete": ("SymbolMRR@5", "SymbolHit@5", "SymbolRecall@5"),
}

RELATION_ABLATION_VARIANTS = {
    "call": "V1-call",
    "reverse_call": "V1-reverse-call",
    "import_module": "V1-import",
    "same_owner": "V1-owner",
    "same_file": "V1-same-file",
}


@dataclass(frozen=True)
class FrozenAblationVariant:
    ablation_id: str
    order: int
    variant: str
    label: str

    @property
    def parameters(self) -> RepoContextV1Parameters:
        return SELECTED_PARAMETERS

    def to_dict(self) -> dict[str, Any]:
        return {
            "ablation_id": self.ablation_id,
            "order": self.order,
            "variant": self.variant,
            "label": self.label,
            "parameters": self.parameters.to_dict(),
            "variant_semantics": frozen_ablation_semantics(
                self.variant,
                self.parameters.to_dict(),
            ),
            "structural_denominator": STRUCTURAL_DENOMINATOR,
        }


FROZEN_VARIANTS = (
    FrozenAblationVariant("A0", 0, "B0", "Frozen Hybrid"),
    FrozenAblationVariant("A1", 1, "V1-A", "Role only"),
    FrozenAblationVariant("A2", 2, "V1-B", "Structure only"),
    FrozenAblationVariant("A3", 3, "V1", "Full RepoContext-v1"),
    FrozenAblationVariant("A4", 4, "V1-call", "Full V1 without call"),
    FrozenAblationVariant("A5", 5, "V1-reverse-call", "Full V1 without reverse call"),
    FrozenAblationVariant("A6", 6, "V1-import", "Full V1 without import"),
    FrozenAblationVariant("A7", 7, "V1-owner", "Full V1 without same owner"),
    FrozenAblationVariant("A8", 8, "V1-same-file", "Full V1 without same file"),
)


def load_phase7c3_dev30(dataset_path: str | Path) -> list[DatasetInstance]:
    path = Path(dataset_path)
    if path.name.lower() == "test.jsonl":
        raise ValueError("Phase 7C.3 refuses Test90 input before reading it.")
    instances = load_dataset_instances_jsonl(path)
    if len(instances) != EXPECTED_DEV_TASK_COUNT:
        raise ValueError(
            f"Phase 7C.3 expects exactly Dev30, got {len(instances)} rows from {path}."
        )
    return instances


def validate_frozen_variants(variants: Iterable[FrozenAblationVariant]) -> None:
    if tuple(variants) != FROZEN_VARIANTS:
        raise ValueError("Phase 7C.3 accepts exactly A0-A8 in frozen order and no tenth variant.")


def validate_variant_parameters(parameters: RepoContextV1Parameters) -> None:
    if parameters != SELECTED_PARAMETERS:
        raise ValueError("Phase 7C.3 variants must reuse the frozen G8 parameters without overrides.")


def verify_pre_ablation_snapshot(
    *,
    selection_manifest_path: str | Path,
    grid_results_path: str | Path,
    design_path: str | Path,
    spec_path: str | Path,
    evidence_path: str | Path,
    graph_stats_path: str | Path,
) -> dict[str, Any]:
    commit = _git_output(["rev-parse", "HEAD"])
    tags = _git_output(["tag", "--points-at", "HEAD"]).splitlines()
    observed = {
        "phase7c2_selection_manifest_sha256": sha256_file(selection_manifest_path),
        "phase7c2_grid_results_sha256": sha256_file(grid_results_path),
        "phase7a_evidence_manifest_sha256": sha256_file(evidence_path),
        "phase7b_design_sha256": sha256_file(design_path),
        "phase7b_spec_sha256": sha256_file(spec_path),
        "phase7c1_graph_stats_sha256": sha256_file(graph_stats_path),
    }
    expected = {
        "phase7c2_selection_manifest_sha256": FROZEN_SELECTION_MANIFEST_SHA256,
        "phase7c2_grid_results_sha256": FROZEN_GRID_RESULTS_SHA256,
        "phase7a_evidence_manifest_sha256": FROZEN_EVIDENCE_SHA256,
        "phase7b_design_sha256": FROZEN_DESIGN_SHA256,
        "phase7b_spec_sha256": FROZEN_SPEC_SHA256,
        "phase7c1_graph_stats_sha256": FROZEN_GRAPH_STATS_SHA256,
    }
    mismatches = {
        key: {"expected": expected[key], "observed": value}
        for key, value in observed.items()
        if value != expected[key]
    }
    if commit != PRE_ABLATION_COMMIT:
        mismatches["pre_ablation_commit"] = {
            "expected": PRE_ABLATION_COMMIT,
            "observed": commit,
        }
    if PRE_ABLATION_TAG not in tags:
        mismatches["pre_ablation_tag"] = {
            "expected": PRE_ABLATION_TAG,
            "observed": tags,
        }

    selection = json.loads(Path(selection_manifest_path).read_text(encoding="utf-8"))
    selected_parameters = selection.get("selected", {})
    expected_parameters = SELECTED_PARAMETERS.to_dict()
    selection_checks = {
        "selected_configuration_id": (
            SELECTED_CONFIGURATION_ID,
            selection.get("selected_configuration_id"),
        ),
        "selected_parameters": (expected_parameters, selected_parameters),
        "selection_status": (
            "selected_by_frozen_protocol",
            selection.get("selection_status"),
        ),
        "grid_modified_after_results": (False, selection.get("grid_modified_after_results")),
        "ablations_executed": (False, selection.get("ablations_executed")),
    }
    for key, (expected_value, observed_value) in selection_checks.items():
        if observed_value != expected_value:
            mismatches[key] = {"expected": expected_value, "observed": observed_value}
    if mismatches:
        raise ValueError(f"Pre-ablation snapshot verification failed: {mismatches}")
    return {
        "status": "PASS",
        "git_commit": commit,
        "git_tags_at_head": tags,
        "selected_configuration_id": SELECTED_CONFIGURATION_ID,
        "selected_parameters": expected_parameters,
        **observed,
    }


def load_frozen_g8_reference(path: str | Path) -> dict[str, Any]:
    if sha256_file(path) != FROZEN_GRID_RESULTS_SHA256:
        raise ValueError("Frozen Phase 7C.2 grid_results.json SHA-256 mismatch.")
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    result = next(
        (item for item in payload.get("grid_results", []) if item.get("config_id") == "G8"),
        None,
    )
    if result is None or result.get("parameters") != SELECTED_PARAMETERS.to_dict():
        raise ValueError("Frozen Phase 7C.2 G8 reference is missing or has different parameters.")
    return result


def evaluate_variant_ranking(
    case: Any,
    results: list[RetrievalResult],
    *,
    graph_signature: str,
    stage_one_reference: dict[str, Any],
    variant: FrozenAblationVariant,
) -> dict[str, Any]:
    validate_variant_parameters(variant.parameters)
    record = evaluate_ranking(
        case,
        results,
        graph_signature=graph_signature,
        stage_one_reference=stage_one_reference,
        config=None,
    )
    record.update(
        {
            "ablation_id": variant.ablation_id,
            "variant": variant.variant,
            "parameters": variant.parameters.to_dict(),
            "variant_semantics": frozen_ablation_semantics(
                variant.variant,
                variant.parameters.to_dict(),
            ),
            "structural_denominator": STRUCTURAL_DENOMINATOR,
        }
    )
    return record


def build_variant_result(
    variant: FrozenAblationVariant,
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    validate_variant_parameters(variant.parameters)
    aggregate = aggregate_evaluation_records(records)
    denominator = int(aggregate["symbol_complete"]["task_count"])
    if denominator != EXPECTED_COMPLETE_SYMBOL_TASK_COUNT:
        raise ValueError(
            f"Complete-symbol denominator must be 21, got {denominator} for {variant.variant}."
        )
    return {
        **variant.to_dict(),
        "complete_symbol_denominator": denominator,
        "aggregate": aggregate,
        "tasks": records,
    }


def validate_variant_result_order(results: Iterable[dict[str, Any]]) -> None:
    observed = [
        (
            result.get("ablation_id"),
            result.get("order"),
            result.get("variant"),
            result.get("parameters"),
        )
        for result in results
    ]
    expected = [
        (
            item.ablation_id,
            item.order,
            item.variant,
            item.parameters.to_dict(),
        )
        for item in FROZEN_VARIANTS
    ]
    if observed != expected:
        raise ValueError("Ablation results must contain exactly A0-A8 in frozen order.")


def audit_shared_variant_inputs(results: list[dict[str, Any]]) -> dict[str, Any]:
    validate_variant_result_order(results)
    tasks_by_variant = {
        result["variant"]: {task["instance_id"]: task for task in result["tasks"]}
        for result in results
    }
    instance_ids = [task["instance_id"] for task in results[0]["tasks"]]
    mismatches: list[dict[str, Any]] = []
    for instance_id in instance_ids:
        tasks = [tasks_by_variant[item.variant][instance_id] for item in FROZEN_VARIANTS]
        candidate_fingerprints = {task["candidate_fingerprint"] for task in tasks}
        candidate_counts = {task["candidate_count"] for task in tasks}
        stage_one_fingerprints = {
            task["stage_one_reference"]["stage_one_fingerprint_sha256"]
            for task in tasks
        }
        graph_signatures = {task["graph_signature_sha256"] for task in tasks}
        if any(
            len(values) != 1
            for values in (
                candidate_fingerprints,
                candidate_counts,
                stage_one_fingerprints,
                graph_signatures,
            )
        ):
            mismatches.append(
                {
                    "instance_id": instance_id,
                    "candidate_fingerprints": sorted(candidate_fingerprints),
                    "candidate_counts": sorted(candidate_counts),
                    "stage_one_fingerprints": sorted(stage_one_fingerprints),
                    "graph_signatures": sorted(graph_signatures),
                }
            )
    return {
        "status": "PASS" if not mismatches else "FAIL",
        "task_count": len(instance_ids),
        "variant_count": len(results),
        "stage_one_builds_per_task": 1,
        "graph_builds_per_task": 1,
        "candidate_universe_reused": not mismatches,
        "mismatches": mismatches,
    }


def compare_variant_to_reference(
    observed: dict[str, Any],
    reference: dict[str, Any],
) -> dict[str, Any]:
    observed_tasks = {task["instance_id"]: task for task in observed["tasks"]}
    reference_tasks = {task["instance_id"]: task for task in reference["tasks"]}
    ranking_mismatches: list[str] = []
    metric_mismatches: list[str] = []
    for instance_id, task in observed_tasks.items():
        frozen = reference_tasks.get(instance_id)
        if frozen is None or _retrieved_identities(task["retrieved"]) != _retrieved_identities(
            frozen["retrieved"]
        ):
            ranking_mismatches.append(instance_id)
            continue
        if task["file_metrics"] != frozen["file_metrics"]:
            metric_mismatches.append(instance_id)
        if task["symbol_metrics"] != frozen.get("symbol_metrics", {}):
            metric_mismatches.append(instance_id)
    aggregate_match = all(
        observed["aggregate"][section] == reference["aggregate"][section]
        for section in ("file", "symbol_complete")
    )
    status = "PASS" if not ranking_mismatches and not metric_mismatches and aggregate_match else "FAIL"
    return {
        "status": status,
        "ranking_mismatch_instance_ids": ranking_mismatches,
        "metric_mismatch_instance_ids": sorted(set(metric_mismatches)),
        "aggregate_metrics_match": aggregate_match,
    }


def metric_delta(
    left: dict[str, Any],
    right: dict[str, Any],
) -> dict[str, dict[str, float]]:
    return {
        section: {
            metric: float(left["aggregate"][section][metric])
            - float(right["aggregate"][section][metric])
            for metric in metrics
        }
        for section, metrics in PRIMARY_METRICS.items()
    }


def build_component_comparison(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_variant = {result["variant"]: result for result in results}
    component_variants = ("B0", "V1-A", "V1-B", "V1")
    comparisons = {
        "V1_minus_B0": metric_delta(by_variant["V1"], by_variant["B0"]),
        "V1-A_minus_B0": metric_delta(by_variant["V1-A"], by_variant["B0"]),
        "V1-B_minus_B0": metric_delta(by_variant["V1-B"], by_variant["B0"]),
        "V1_minus_V1-A": metric_delta(by_variant["V1"], by_variant["V1-A"]),
        "V1_minus_V1-B": metric_delta(by_variant["V1"], by_variant["V1-B"]),
    }
    return {
        "phase": PHASE,
        "variants": [
            {
                "variant": variant,
                "aggregate": {
                    section: {
                        metric: by_variant[variant]["aggregate"][section][metric]
                        for metric in metrics
                    }
                    for section, metrics in PRIMARY_METRICS.items()
                },
            }
            for variant in component_variants
        ],
        "comparisons": comparisons,
        "interpretation_scope": "descriptive_only",
        "non_additivity_note": (
            "Role gating depends on activity, while structural propagation can activate candidates; "
            "component deltas are not an additive or causally independent decomposition."
        ),
    }


def build_relation_contribution_summary(
    results: list[dict[str, Any]],
) -> dict[str, Any]:
    by_variant = {result["variant"]: result for result in results}
    full = by_variant["V1"]
    relations: list[dict[str, Any]] = []
    for relation, ablated_variant in RELATION_ABLATION_VARIANTS.items():
        ablated = by_variant[ablated_variant]
        contribution: dict[str, dict[str, dict[str, Any]]] = {}
        for section, metrics in CONTRIBUTION_METRICS.items():
            contribution[section] = {}
            for metric in metrics:
                value = float(full["aggregate"][section][metric]) - float(
                    ablated["aggregate"][section][metric]
                )
                contribution[section][metric] = {
                    "value": value,
                    "direction": _contribution_direction(value),
                }
        relations.append(
            {
                "relation": relation,
                "full_variant": "V1",
                "ablated_variant": ablated_variant,
                "contribution": contribution,
            }
        )
    return {
        "phase": PHASE,
        "sign_convention": "Metric(V1) - Metric(V1-r)",
        "positive_meaning": "removing the relation hurts aggregate performance",
        "negative_meaning": "removing the relation improves aggregate performance",
        "relations": relations,
        "method_modified_after_results": False,
    }


def build_per_task_ablation_deltas(
    results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_variant = {result["variant"]: result for result in results}
    full_tasks = {task["instance_id"]: task for task in by_variant["V1"]["tasks"]}
    rows: list[dict[str, Any]] = []
    for relation, ablated_variant in RELATION_ABLATION_VARIANTS.items():
        ablated_tasks = {
            task["instance_id"]: task for task in by_variant[ablated_variant]["tasks"]
        }
        for instance_id, full in full_tasks.items():
            ablated = ablated_tasks[instance_id]
            full_file_rank = _best_rank(full["gold_file_ranks"])
            ablated_file_rank = _best_rank(ablated["gold_file_ranks"])
            row: dict[str, Any] = {
                "instance_id": instance_id,
                "repo": full["repo"],
                "relation": relation,
                "ablated_variant": ablated_variant,
                "full_v1_best_gold_file_rank": full_file_rank,
                "ablated_best_gold_file_rank": ablated_file_rank,
                "file_rank_change": _rank_change_after_removal(
                    full_file_rank,
                    ablated_file_rank,
                ),
                "full_v1_file_hit5": full_file_rank is not None,
                "ablated_file_hit5": ablated_file_rank is not None,
                "full_hit_to_ablation_miss": (
                    full_file_rank is not None and ablated_file_rank is None
                ),
                "full_miss_to_ablation_hit": (
                    full_file_rank is None and ablated_file_rank is not None
                ),
                "symbol_gold_status": full["symbol_gold_status"],
                "complete_symbol": None,
            }
            if full["symbol_gold_status"] == "complete":
                full_symbol_rank = _best_rank(full["gold_complete_symbol_ranks"] or [])
                ablated_symbol_rank = _best_rank(ablated["gold_complete_symbol_ranks"] or [])
                row["complete_symbol"] = {
                    "full_v1_best_gold_symbol_rank": full_symbol_rank,
                    "ablated_best_gold_symbol_rank": ablated_symbol_rank,
                    "rank_change": _rank_change_after_removal(
                        full_symbol_rank,
                        ablated_symbol_rank,
                    ),
                    "full_v1_hit5": full_symbol_rank is not None,
                    "ablated_hit5": ablated_symbol_rank is not None,
                    "full_hit_to_ablation_miss": (
                        full_symbol_rank is not None and ablated_symbol_rank is None
                    ),
                    "full_miss_to_ablation_hit": (
                        full_symbol_rank is None and ablated_symbol_rank is not None
                    ),
                }
            rows.append(row)
    return rows


def measure_relation_exposure(
    graph: StructuralGraph,
    stage_one: list[RetrievalResult],
    *,
    k_seed: int,
) -> dict[str, dict[str, Any]]:
    seed_ids = [candidate_identity(result.chunk) for result in stage_one[:k_seed]]
    seed_norm = {identity: 0.0 for identity in graph.nodes}
    for result in stage_one:
        seed_norm[candidate_identity(result.chunk)] = normalize_hybrid_seed(result.score)
    supports = propagate_relation_supports(graph, seed_norm, seed_ids)
    output: dict[str, dict[str, Any]] = {}
    for relation in STRUCTURAL_RELATIONS:
        outgoing_seed_count = sum(graph.out_degree(seed, relation) > 0 for seed in seed_ids)
        values = [value for value in supports[relation].values() if value > 0.0]
        output[relation] = {
            "seed_with_outgoing_edge_count": outgoing_seed_count,
            "has_seed_with_outgoing_edges": outgoing_seed_count > 0,
            "nonzero_supported_candidate_count": len(values),
            "has_nonzero_candidate_support": bool(values),
            "nonzero_support_values": values,
        }
    return output


def aggregate_relation_exposure(
    task_measurements: list[dict[str, Any]],
) -> dict[str, Any]:
    relations: dict[str, Any] = {}
    for relation in STRUCTURAL_RELATIONS:
        records = [task["relations"][relation] for task in task_measurements]
        candidate_counts = [record["nonzero_supported_candidate_count"] for record in records]
        pooled_supports = [
            value
            for record in records
            for value in record["nonzero_support_values"]
        ]
        relations[relation] = {
            "task_count_with_top_k_seed_outgoing_edges": sum(
                record["has_seed_with_outgoing_edges"] for record in records
            ),
            "task_count_with_nonzero_candidate_support": sum(
                record["has_nonzero_candidate_support"] for record in records
            ),
            "nonzero_supported_candidate_count": _summary_stats(candidate_counts),
            "relation_support_among_nonzero_candidates": {
                "observation_count": len(pooled_supports),
                **_summary_stats(pooled_supports),
            },
            "tasks": [
                {
                    "instance_id": task_measurements[index]["instance_id"],
                    "seed_with_outgoing_edge_count": record["seed_with_outgoing_edge_count"],
                    "has_seed_with_outgoing_edges": record["has_seed_with_outgoing_edges"],
                    "nonzero_supported_candidate_count": record[
                        "nonzero_supported_candidate_count"
                    ],
                    "has_nonzero_candidate_support": record[
                        "has_nonzero_candidate_support"
                    ],
                    "nonzero_support": _summary_stats(record["nonzero_support_values"]),
                }
                for index, record in enumerate(records)
            ],
        }
    return {
        "phase": PHASE,
        "k_seed": SELECTED_PARAMETERS.k_seed,
        "task_count": len(task_measurements),
        "relations": relations,
        "descriptive_only": True,
    }


def build_difficulty_slices(results: list[dict[str, Any]]) -> dict[str, Any]:
    included = {"B0", "V1-A", "V1-B", "V1"}
    return {
        result["variant"]: result["aggregate"]["difficulty_groups"]
        for result in results
        if result["variant"] in included
    }


def compare_repeat_result(
    original: dict[str, Any],
    repeated: dict[str, Any],
) -> dict[str, Any]:
    original_tasks = {task["instance_id"]: task for task in original["tasks"]}
    repeated_tasks = {task["instance_id"]: task for task in repeated["tasks"]}
    ranking_mismatches: list[str] = []
    graph_mismatches: list[str] = []
    stage_one_mismatches: list[str] = []
    for instance_id, original_task in original_tasks.items():
        repeated_task = repeated_tasks.get(instance_id)
        if repeated_task is None:
            ranking_mismatches.append(instance_id)
            graph_mismatches.append(instance_id)
            stage_one_mismatches.append(instance_id)
            continue
        if _retrieved_identities(original_task["retrieved"]) != _retrieved_identities(
            repeated_task["retrieved"]
        ):
            ranking_mismatches.append(instance_id)
        if original_task["graph_signature_sha256"] != repeated_task["graph_signature_sha256"]:
            graph_mismatches.append(instance_id)
        if (
            original_task["stage_one_reference"]["stage_one_fingerprint_sha256"]
            != repeated_task["stage_one_reference"]["stage_one_fingerprint_sha256"]
        ):
            stage_one_mismatches.append(instance_id)
    aggregate_match = original["aggregate"] == repeated["aggregate"]
    status = (
        "PASS"
        if aggregate_match
        and not ranking_mismatches
        and not graph_mismatches
        and not stage_one_mismatches
        else "FAIL"
    )
    return {
        "status": status,
        "aggregate_metrics_identical": aggregate_match,
        "ordered_top_k_identity_mismatch_instance_ids": ranking_mismatches,
        "graph_signature_mismatch_instance_ids": graph_mismatches,
        "stage_one_fingerprint_mismatch_instance_ids": stage_one_mismatches,
    }


def build_ablation_manifest(
    *,
    preflight: dict[str, Any],
    shared_input_audit: dict[str, Any],
    graph_audit: dict[str, Any],
    b0_audit: dict[str, Any],
    v1_audit: dict[str, Any],
    reproducibility: dict[str, Any],
) -> dict[str, Any]:
    return {
        "phase": PHASE,
        "status": "fixed_parameter_ablation_complete",
        "selected_configuration_source": "data/phase7c2/selection_manifest.json",
        "selected_configuration_id": SELECTED_CONFIGURATION_ID,
        "selected_parameters": SELECTED_PARAMETERS.to_dict(),
        "variant_order": [item.to_dict() for item in FROZEN_VARIANTS],
        "fixed_structural_denominator": STRUCTURAL_DENOMINATOR,
        "ablation_specific_retuning": False,
        "grid_expanded": False,
        "method_semantics_modified": False,
        "test90_accessed": False,
        "v2_designed": False,
        "phase7c2_selection_manifest_sha256": preflight[
            "phase7c2_selection_manifest_sha256"
        ],
        "phase7b_design_sha256": preflight["phase7b_design_sha256"],
        "phase7b_spec_sha256": preflight["phase7b_spec_sha256"],
        "phase7c1_graph_stats_sha256": preflight["phase7c1_graph_stats_sha256"],
        "phase7a_evidence_manifest_sha256": preflight[
            "phase7a_evidence_manifest_sha256"
        ],
        "pre_ablation_git_commit": preflight["git_commit"],
        "pre_ablation_git_tag": PRE_ABLATION_TAG,
        "shared_input_audit": shared_input_audit,
        "graph_audit": graph_audit,
        "b0_reproduction": b0_audit,
        "v1_g8_reproduction": v1_audit,
        "reproducibility": reproducibility,
        "selected_configuration_changed_by_ablation_results": False,
        "selected_grid_boundary_limitation": {
            "K_seed_at_upper_boundary": True,
            "lambda_struct_at_upper_boundary": True,
            "lambda_role_at_upper_boundary": True,
            "grid_expansion_executed": False,
        },
    }


def render_summary(
    *,
    results: list[dict[str, Any]],
    component_comparison: dict[str, Any],
    relation_contributions: dict[str, Any],
    per_task_deltas: list[dict[str, Any]],
    reproducibility: dict[str, Any],
) -> str:
    lines = [
        "# RepoContext Phase 7C.3",
        "",
        "## Frozen Variants",
        "",
        "| ID | Variant | FileMRR@5 | FileHit@5 | FileRecall@5 | SymbolMRR@5 | SymbolHit@5 | SymbolRecall@5 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for result in results:
        file_metrics = result["aggregate"]["file"]
        symbol_metrics = result["aggregate"]["symbol_complete"]
        lines.append(
            "| {ablation_id} | {variant} | {fmrr} | {fhit} | {frecall} | "
            "{smrr} | {shit} | {srecall} |".format(
                ablation_id=result["ablation_id"],
                variant=result["variant"],
                fmrr=_format_metric(file_metrics["FileMRR@5"]),
                fhit=_format_metric(file_metrics["FileHit@5"]),
                frecall=_format_metric(file_metrics["FileRecall@5"]),
                smrr=_format_metric(symbol_metrics["SymbolMRR@5"]),
                shit=_format_metric(symbol_metrics["SymbolHit@5"]),
                srecall=_format_metric(symbol_metrics["SymbolRecall@5"]),
            )
        )
    lines.extend(
        [
            "",
            "## Relation Contribution",
            "",
            "Contribution is defined as `Metric(V1) - Metric(V1-r)`. Positive means removal hurts; negative means removal helps.",
            "",
            "| Relation | FileMRR@5 | FileHit@5 | FileRecall@5 | SymbolMRR@5 | SymbolHit@5 | SymbolRecall@5 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for item in relation_contributions["relations"]:
        file_values = item["contribution"]["file"]
        symbol_values = item["contribution"]["symbol_complete"]
        lines.append(
            "| {relation} | {fmrr} | {fhit} | {frecall} | {smrr} | {shit} | {srecall} |".format(
                relation=item["relation"],
                fmrr=_format_metric(file_values["FileMRR@5"]["value"]),
                fhit=_format_metric(file_values["FileHit@5"]["value"]),
                frecall=_format_metric(file_values["FileRecall@5"]["value"]),
                smrr=_format_metric(symbol_values["SymbolMRR@5"]["value"]),
                shit=_format_metric(symbol_values["SymbolHit@5"]["value"]),
                srecall=_format_metric(symbol_values["SymbolRecall@5"]["value"]),
            )
        )
    lines.extend(
        [
            "",
            "## Interpretation Guardrails",
            "",
            f"- {component_comparison['non_additivity_note']}",
            "- G8 lies at the upper boundary of all three preregistered dimensions; the grid was not expanded.",
            "- No relation was removed and no parameter was changed after observing ablations.",
            "",
            "## Per-task Effects",
            "",
        ]
    )
    for relation in RELATION_ABLATION_VARIANTS:
        rows = [row for row in per_task_deltas if row["relation"] == relation]
        counts = {
            label: sum(row["file_rank_change"] == label for row in rows)
            for label in ("improved_after_removal", "unchanged", "worsened_after_removal")
        }
        lines.append(
            f"- `{relation}`: improved {counts['improved_after_removal']}, "
            f"unchanged {counts['unchanged']}, worsened {counts['worsened_after_removal']}."
        )
    lines.extend(
        [
            "",
            "## Reproducibility",
            "",
            f"Status: **{reproducibility['status']}**.",
            "",
            "Test90 was not accessed. No retuning, grid expansion, or V2 redesign was performed.",
            "",
        ]
    )
    return "\n".join(lines)


def write_phase7c3_artifacts(
    *,
    output_dir: str | Path,
    results: list[dict[str, Any]],
    manifest: dict[str, Any],
    component_comparison: dict[str, Any],
    relation_contributions: dict[str, Any],
    per_task_deltas: list[dict[str, Any]],
    relation_exposure: dict[str, Any],
    difficulty_slices: dict[str, Any],
    dense_cache_audit: dict[str, Any],
    summary: str,
) -> dict[str, Path]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    payload = {
        "phase": PHASE,
        "variant_count": len(results),
        "selected_configuration_id": SELECTED_CONFIGURATION_ID,
        "selected_parameters": SELECTED_PARAMETERS.to_dict(),
        "complete_symbol_denominator": EXPECTED_COMPLETE_SYMBOL_TASK_COUNT,
        "fixed_structural_denominator": STRUCTURAL_DENOMINATOR,
        "variants": results,
        "difficulty_slices": difficulty_slices,
        "dense_cache_audit": dense_cache_audit,
        "test90_accessed": False,
        "ablation_specific_retuning": False,
    }
    return {
        "ablation_results": _write_json(output / "ablation_results.json", payload),
        "ablation_results_jsonl": _write_jsonl(output / "ablation_results.jsonl", results),
        "ablation_manifest": _write_json(output / "ablation_manifest.json", manifest),
        "component_comparison": _write_json(
            output / "component_comparison.json",
            component_comparison,
        ),
        "relation_contribution_summary": _write_json(
            output / "relation_contribution_summary.json",
            relation_contributions,
        ),
        "per_task_ablation_deltas": _write_jsonl(
            output / "per_task_ablation_deltas.jsonl",
            per_task_deltas,
        ),
        "relation_exposure": _write_json(
            output / "relation_exposure.json",
            relation_exposure,
        ),
        "summary": _write_text(output / "summary.md", summary),
    }


def _rank_change_after_removal(full_rank: int | None, ablated_rank: int | None) -> str:
    full_value = full_rank if full_rank is not None else math.inf
    ablated_value = ablated_rank if ablated_rank is not None else math.inf
    if ablated_value < full_value:
        return "improved_after_removal"
    if ablated_value > full_value:
        return "worsened_after_removal"
    return "unchanged"


def _best_rank(records: list[dict[str, Any]]) -> int | None:
    ranks = [int(record["rank"]) for record in records if record.get("rank") is not None]
    return min(ranks) if ranks else None


def _retrieved_identities(records: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            record["file"],
            record["symbol"],
            record["chunk_type"],
            int(record["start_line"]),
            int(record["end_line"]),
        )
        for record in records
    ]


def _contribution_direction(value: float) -> str:
    if math.isclose(value, 0.0, rel_tol=0.0, abs_tol=1e-15):
        return "zero"
    return "positive" if value > 0.0 else "negative"


def _summary_stats(values: list[float | int]) -> dict[str, float | int]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "max": 0.0}
    return {
        "mean": float(statistics.fmean(values)),
        "median": float(statistics.median(values)),
        "max": float(max(values)),
    }


def _format_metric(value: float) -> str:
    return f"{float(value):.6f}"


def _write_json(path: Path, payload: Any) -> Path:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def _write_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> Path:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
            handle.write("\n")
    return path


def _write_text(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _git_output(arguments: list[str]) -> str:
    return subprocess.check_output(["git", *arguments], text=True).strip()
