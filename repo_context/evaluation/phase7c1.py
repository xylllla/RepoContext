from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Any, Iterable

from repo_context.dataset.schema import DatasetInstance, load_dataset_instances_jsonl, normalize_repo_path
from repo_context.evaluation.phase7b import (
    STRUCTURAL_DENOMINATOR,
    STRUCTURAL_RELATIONS,
    classify_candidate_role,
    phase7c_grid,
)
from repo_context.index import RepoIndex
from repo_context.structure_graph import (
    FORMAL_CHUNK_TYPES,
    CandidateIdentity,
    ParseFailure,
    StructuralGraph,
    applicable_resolved_import_modules,
    diagnose_graph_parse_failure,
    validate_import_semantics,
)

FROZEN_DESIGN_SHA256 = "5bd9aabeaf5afcf6085e6f2f84e5f7a3c9df3742d25ea4ec251929a74147ad21"
FROZEN_SPEC_SHA256 = "3b6f637cebf9778df43c5a9639af8699a317d86c65ca7daa553cbc4581f65aaf"
FROZEN_PHASE7A_MANIFEST_SHA256 = "005c11d7493fbfdd2bd40049363d2d7c6a31ea5da3a4f34c2722ea33720dc483"


def load_phase7c1_dev30(dataset_path: str | Path) -> list[DatasetInstance]:
    path = Path(dataset_path)
    lowered = {part.lower() for part in path.parts}
    if path.name.lower() == "test.jsonl" or "test90" in lowered:
        raise ValueError("Phase 7C.1 graph verification refuses Test90 input.")
    instances = load_dataset_instances_jsonl(path)
    if len(instances) != 30:
        raise ValueError(f"Phase 7C.1 expects exactly Dev30, got {len(instances)} rows from {path}.")
    return instances


def verify_frozen_design_identity(workspace_root: str | Path = ".") -> dict[str, str]:
    root = Path(workspace_root)
    paths = {
        "design_sha256": root / "data/phase7b/repocontext_v1_design.md",
        "spec_sha256": root / "data/phase7b/repocontext_v1_spec.json",
        "phase7a_evidence_manifest_sha256": root / "data/phase7b/phase7a_evidence_manifest.json",
    }
    actual = {name: sha256_file(path) for name, path in paths.items()}
    expected = {
        "design_sha256": FROZEN_DESIGN_SHA256,
        "spec_sha256": FROZEN_SPEC_SHA256,
        "phase7a_evidence_manifest_sha256": FROZEN_PHASE7A_MANIFEST_SHA256,
    }
    mismatches = {name: (expected[name], actual[name]) for name in expected if expected[name] != actual[name]}
    if mismatches:
        raise ValueError(f"Frozen Phase 7B identity mismatch: {mismatches}")
    return actual


def build_relation_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    edge_totals = Counter()
    role_totals = Counter()
    for record in records:
        edge_totals.update(record["edge_counts"])
        role_totals.update(record["role_counts"])
    return {
        "phase": "7C.1",
        "scope": "Dev30 structural graph only; no retrieval or Gold metrics",
        "task_count": len(records),
        "candidate_count": sum(int(record["candidate_count"]) for record in records),
        "role_counts": {
            role: role_totals[role]
            for role in ("implementation", "test", "other/support")
        },
        "edge_counts": {relation: edge_totals[relation] for relation in STRUCTURAL_RELATIONS},
        "relations": list(STRUCTURAL_RELATIONS),
        "fixed_structural_denominator": STRUCTURAL_DENOMINATOR,
    }


def build_resolution_diagnostics(records: list[dict[str, Any]]) -> dict[str, Any]:
    reasons = Counter()
    for record in records:
        reasons.update(record["call_resolution_reasons"])
    return {
        "phase": "7C.1",
        "scope": "Dev30 graph construction only",
        "task_count": len(records),
        "call_extraction_count": sum(int(record["call_extraction_count"]) for record in records),
        "call_resolved_count": sum(int(record["call_resolved_count"]) for record in records),
        "call_ambiguous_count": sum(int(record["call_ambiguous_count"]) for record in records),
        "call_unresolved_count": sum(int(record["call_unresolved_count"]) for record in records),
        "call_resolution_reasons": dict(sorted(reasons.items())),
        "import_resolved_count": sum(int(record["import_resolved_count"]) for record in records),
        "import_unresolved_count": sum(int(record["import_unresolved_count"]) for record in records),
        "import_forward_edge_count": sum(int(record["import_forward_edge_count"]) for record in records),
        "import_reverse_edge_count": sum(int(record["import_reverse_edge_count"]) for record in records),
        "per_task": [
            {
                "instance_id": record["instance_id"],
                "call_resolution_reasons": record["call_resolution_reasons"],
                "import_resolved_count": record["import_resolved_count"],
                "import_unresolved_count": record["import_unresolved_count"],
            }
            for record in records
        ],
    }


def build_implementation_manifest(hashes: dict[str, str]) -> dict[str, Any]:
    return {
        "phase": "7C.1",
        "status": "implementation_verified_before_dev_tuning",
        "method_id": "repocontext_v1",
        "design_sha256": hashes["design_sha256"],
        "spec_sha256": hashes["spec_sha256"],
        "phase7a_evidence_manifest_sha256": hashes["phase7a_evidence_manifest_sha256"],
        "candidate_identity": ["file_path", "symbol", "chunk_type", "start_line", "end_line"],
        "implemented_relations": list(STRUCTURAL_RELATIONS),
        "fixed_structural_denominator": STRUCTURAL_DENOMINATOR,
        "true_call_policy": "ast.Call.func only; direct lexical body; nested formal declarations excluded",
        "call_resolution_policy": [
            "unique same-owner direct formal method",
            "unique same-file formal symbol",
            "unique formal symbol in a deterministically resolved imported repository-local module",
            "otherwise no edge; ambiguity and self loops rejected; no repository-global fallback",
        ],
        "import_resolution_policy": "AST bindings and deterministic repository-local Python module map only",
        "role_gating_policy": "role contribution applies only when seed_norm > 0 or structural_support > 0",
        "tie_break": [
            "final v1 score descending",
            "frozen Hybrid Stage-1 rank ascending with missing rank infinity",
            "candidate identity ascending",
        ],
        "frozen_grid": phase7c_grid(),
        "test90_accessed": False,
        "phase7c_grid_executed": False,
        "retrieval_metrics_computed": False,
    }


def build_parse_failure_record(
    instance: DatasetInstance,
    index: RepoIndex,
    graph: StructuralGraph,
    failure: ParseFailure,
) -> dict[str, Any]:
    file_path = normalize_repo_path(failure.file_path)
    chunks = [chunk for chunk in index.chunks if normalize_repo_path(chunk.file_path) == file_path]
    chunk_types = Counter(chunk.chunk_type for chunk in chunks)
    formal_count = sum(chunk.chunk_type in FORMAL_CHUNK_TYPES for chunk in chunks)
    role = classify_candidate_role(file_path)
    audit_role = "other-support" if role == "other/support" else role
    reproduced = diagnose_graph_parse_failure(index.repo_root / file_path, file_path)

    if reproduced is None:
        reproduction_outcome = "C_graph_failure_not_reproduced"
    elif reproduced.exception_type == "SyntaxError":
        reproduction_outcome = "A_source_syntax_rejected"
    elif reproduced.exception_type == "OSError":
        reproduction_outcome = "B_source_missing_or_unreadable"
    else:
        reproduction_outcome = "C_graph_failure_under_valid_or_unexpected_source"

    contains_gold_symbol = any(
        normalize_repo_path(symbol.file) == file_path
        for symbol in instance.gold_edit_symbols
    )
    complete_formal_gold = instance.symbol_gold_status == "complete" and contains_gold_symbol
    block_reasons: list[str] = []
    if reproduction_outcome.startswith(("B_", "C_")):
        block_reasons.append(reproduction_outcome)
    if formal_count:
        block_reasons.append("FORMAL_STRUCTURE_LOSS")
    if complete_formal_gold:
        block_reasons.append("COMPLETE_FORMAL_GOLD_INTERSECTION")

    return {
        "instance_id": instance.instance_id,
        "repo": instance.repo,
        "base_commit": instance.base_commit,
        "file_path": file_path,
        "candidate_count_in_file": len(chunks),
        "candidate_chunk_types": sorted(chunk_types),
        "candidate_chunk_type_counts": dict(sorted(chunk_types.items())),
        "formal_candidate_count": formal_count,
        "candidate_roles": {
            "implementation": len(chunks) if audit_role == "implementation" else 0,
            "test": len(chunks) if audit_role == "test" else 0,
            "other-support": len(chunks) if audit_role == "other-support" else 0,
        },
        "candidate_role": audit_role,
        "exception_type": failure.exception_type,
        "exception_class": failure.exception_class,
        "exception_message": failure.exception_message,
        "line": failure.line,
        "reason_category": failure.reason_category,
        "reproduction_outcome": reproduction_outcome,
        "reproduced_exception_type": reproduced.exception_type if reproduced else None,
        "reproduced_exception_class": reproduced.exception_class if reproduced else None,
        "reproduced_exception_message": reproduced.exception_message if reproduced else None,
        "reproduced_line": reproduced.line if reproduced else None,
        "candidate_shape_impact": (
            "FORMAL_STRUCTURE_LOSS" if formal_count else "NO_FORMAL_STRUCTURE_LOSS"
        ),
        "is_gold_edit_file": file_path in {normalize_repo_path(path) for path in instance.gold_edit_files},
        "contains_gold_edit_symbol": contains_gold_symbol,
        "contains_complete_status_formal_gold_symbol": complete_formal_gold,
        "block_reasons": block_reasons,
        "blocked": bool(block_reasons),
        "graph_node_count_unchanged": len(graph.nodes) == len(index.chunks),
    }


def build_parse_failure_summary(
    records: list[dict[str, Any]],
    *,
    total_candidate_count: int,
    total_formal_candidate_count: int,
) -> dict[str, Any]:
    failed_candidates = sum(int(record["candidate_count_in_file"]) for record in records)
    failed_formal = sum(int(record["formal_candidate_count"]) for record in records)
    by_repo = Counter(record["repo"] for record in records)
    by_role = Counter(record["candidate_role"] for record in records)
    by_shape = Counter(record["candidate_shape_impact"] for record in records)
    by_reason = Counter(record["reason_category"] for record in records)
    affected_tasks = sorted({record["instance_id"] for record in records})
    unique_files = sorted({(record["repo"], record["file_path"]) for record in records})
    blockers = [
        {
            "instance_id": record["instance_id"],
            "file_path": record["file_path"],
            "reasons": record["block_reasons"],
        }
        for record in records
        if record["blocked"]
    ]
    return {
        "phase": "7C.1 final pre-metric gate",
        "total_failure_occurrences": len(records),
        "affected_task_count": len(affected_tasks),
        "affected_instance_ids": affected_tasks,
        "unique_failed_file_count": len(unique_files),
        "unique_failed_files": [
            {"repo": repo, "file_path": file_path}
            for repo, file_path in unique_files
        ],
        "by_repo": dict(sorted(by_repo.items())),
        "by_role": dict(sorted(by_role.items())),
        "by_chunk_shape": dict(sorted(by_shape.items())),
        "by_reason_category": dict(sorted(by_reason.items())),
        "candidate_weighted_structural_parse_coverage": {
            "total_candidates": total_candidate_count,
            "failed_file_candidates": failed_candidates,
            "coverage": _coverage(total_candidate_count, failed_candidates),
        },
        "formal_candidate_structural_parse_coverage": {
            "total_formal_candidates": total_formal_candidate_count,
            "failed_file_formal_candidates": failed_formal,
            "coverage": _coverage(total_formal_candidate_count, failed_formal),
        },
        "gold_edit_file_intersection_count": sum(record["is_gold_edit_file"] for record in records),
        "gold_edit_symbol_intersection_count": sum(
            record["contains_gold_edit_symbol"] for record in records
        ),
        "complete_formal_gold_intersection_count": sum(
            record["contains_complete_status_formal_gold_symbol"] for record in records
        ),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "gate_status": "BLOCK" if blockers else "PASS",
    }


def render_parse_failure_audit(summary: dict[str, Any]) -> str:
    candidate_coverage = summary["candidate_weighted_structural_parse_coverage"]
    formal_coverage = summary["formal_candidate_structural_parse_coverage"]
    lines = [
        "# Phase 7C.1 Parse Failure Audit",
        "",
        "This audit reproduces graph-side source loading and `ast.parse` without modifying source files.",
        "",
        f"- Failure occurrences: {summary['total_failure_occurrences']}",
        f"- Affected tasks: {summary['affected_task_count']}",
        f"- Unique `(repo, file_path)` failures: {summary['unique_failed_file_count']}",
        f"- Candidate-weighted structural parse coverage: {candidate_coverage['coverage']:.12f}",
        f"- Formal-candidate structural parse coverage: {formal_coverage['coverage']:.12f}",
        f"- Gold edit file intersections: {summary['gold_edit_file_intersection_count']}",
        f"- Gold edit symbol intersections: {summary['gold_edit_symbol_intersection_count']}",
        f"- Complete formal Gold intersections: {summary['complete_formal_gold_intersection_count']}",
        f"- Gate status: **{summary['gate_status']}**",
        "",
        "## Causes",
        "",
    ]
    lines.extend(f"- `{key}`: {value}" for key, value in summary["by_reason_category"].items())
    lines.extend(["", "## Candidate Shape", ""])
    lines.extend(f"- `{key}`: {value}" for key, value in summary["by_chunk_shape"].items())
    if summary["blockers"]:
        lines.extend(["", "## Blockers", ""])
        for blocker in summary["blockers"]:
            lines.append(
                f"- `{blocker['instance_id']}::{blocker['file_path']}`: {', '.join(blocker['reasons'])}"
            )
    return "\n".join(lines) + "\n"


def build_import_task_audit(
    instance: DatasetInstance,
    graph: StructuralGraph,
) -> tuple[dict[str, Any], list[int]]:
    validation = validate_import_semantics(graph)
    applicable = applicable_resolved_import_modules(graph)
    degrees = [graph.out_degree(identity, "import_module") for identity in sorted(graph.nodes)]
    sources = sorted(
        (
            {
                "instance_id": instance.instance_id,
                "repo": instance.repo,
                "source_candidate": list(identity),
                "source_file": graph.nodes[identity].file_path,
                "resolved_imported_module_count": len(applicable[identity]),
                "import_module_out_degree": graph.out_degree(identity, "import_module"),
            }
            for identity in graph.nodes
        ),
        key=lambda item: (
            -item["import_module_out_degree"],
            item["instance_id"],
            item["source_candidate"],
        ),
    )[:20]
    return (
        {
            "instance_id": instance.instance_id,
            "repo": instance.repo,
            "base_commit": instance.base_commit,
            "forward_edge_count": validation.forward_edge_count,
            "reverse_edge_count": validation.reverse_edge_count,
            "union_edge_count": validation.union_edge_count,
            "justified_forward_edge_count": validation.justified_forward_edge_count,
            "out_degree": degree_statistics(degrees),
            "semantic_validation_ok": validation.ok,
            "semantic_validation_errors": list(validation.errors),
            "top_import_sources": sources,
        },
        degrees,
    )


def build_import_density_summary(
    records: list[dict[str, Any]],
    repo_degrees: dict[str, list[int]],
) -> dict[str, Any]:
    repo_names = sorted({record["repo"] for record in records})
    top_sources = sorted(
        (source for record in records for source in record["top_import_sources"]),
        key=lambda item: (
            -item["import_module_out_degree"],
            item["instance_id"],
            item["source_candidate"],
        ),
    )[:20]
    blockers = [
        {
            "instance_id": record["instance_id"],
            "errors": record["semantic_validation_errors"],
        }
        for record in records
        if not record["semantic_validation_ok"]
    ]
    return {
        "phase": "7C.1 final pre-metric gate",
        "scope": "descriptive import relation QA only; scoring unchanged",
        "task_count": len(records),
        "forward_edge_count": sum(record["forward_edge_count"] for record in records),
        "reverse_edge_count": sum(record["reverse_edge_count"] for record in records),
        "union_edge_count": sum(record["union_edge_count"] for record in records),
        "out_degree": degree_statistics(
            [degree for values in repo_degrees.values() for degree in values]
        ),
        "by_repo": {
            repo: {
                "task_count": sum(record["repo"] == repo for record in records),
                "forward_edge_count": sum(
                    record["forward_edge_count"] for record in records if record["repo"] == repo
                ),
                "reverse_edge_count": sum(
                    record["reverse_edge_count"] for record in records if record["repo"] == repo
                ),
                "union_edge_count": sum(
                    record["union_edge_count"] for record in records if record["repo"] == repo
                ),
                "out_degree": degree_statistics(repo_degrees[repo]),
            }
            for repo in repo_names
        },
        "top_20_import_sources": top_sources,
        "semantic_mismatch_count": len(blockers),
        "semantic_mismatches": blockers,
        "gate_status": "BLOCK" if blockers else "PASS",
        "scoring_changed": False,
        "relation_pruning_applied": False,
        "degree_cap_applied": False,
    }


def degree_statistics(values: list[int]) -> dict[str, float | int]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "p95": 0.0, "max": 0}
    ordered = sorted(values)
    position = (len(ordered) - 1) * 0.95
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        p95 = float(ordered[lower])
    else:
        fraction = position - lower
        p95 = ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction
    return {
        "mean": sum(ordered) / len(ordered),
        "median": float(median(ordered)),
        "p95": p95,
        "max": ordered[-1],
    }


def _coverage(total: int, failed: int) -> float:
    if total == 0:
        return 1.0
    return (total - failed) / total


def frozen_case_check(instance_id: str, graph: StructuralGraph) -> dict[str, Any]:
    specifications = {
        "psf__requests-1724": {
            "source": ("requests/api.py", "request"),
            "target": ("requests/sessions.py", "Session.request"),
            "relation": "call",
            "discussion": "public request helper to Session.request through a runtime object qualifier",
        },
        "pydata__xarray-3095": {
            "source": ("xarray/core/dataset.py", "Dataset.copy"),
            "target": ("xarray/core/variable.py", "IndexVariable.copy"),
            "relation": "call",
            "discussion": "public Dataset.copy to internal IndexVariable.copy",
        },
        "pylint-dev__pylint-4604": {
            "source": ("pylint/checkers/variables.py", "VariablesChecker.leave_functiondef"),
            "target": ("pylint/checkers/variables.py", "VariablesChecker._store_type_annotation_node"),
            "relation": "call",
            "discussion": "same-owner checker call",
        },
        "pydata__xarray-3677": {
            "source": ("xarray/core/merge.py", "dataset_merge_method"),
            "target": ("xarray/core/dataset.py", "Dataset.merge"),
            "relation": "reverse_call",
            "discussion": "helper seed back to the public Dataset.merge caller",
        },
    }
    specification = specifications[instance_id]
    source_matches = _find_candidates(graph, *specification["source"])
    target_matches = _find_candidates(graph, *specification["target"])
    observed = False
    if len(source_matches) == 1 and len(target_matches) == 1:
        observed = graph.has_edge(specification["relation"], source_matches[0], target_matches[0])
    return {
        "instance_id": instance_id,
        "discussion": specification["discussion"],
        "relation": specification["relation"],
        "source": _candidate_label(source_matches),
        "target": _candidate_label(target_matches),
        "status": "PRESENT" if observed else "ABSENT",
        "note": (
            "Observed mechanically under the frozen resolver."
            if observed
            else "No edge was created under the frozen resolver; no fallback or Gold-based edge was added."
        ),
    }


def render_frozen_case_checks(checks: Iterable[dict[str, Any]]) -> str:
    lines = [
        "# Phase 7C.1 Frozen Case Graph Checks",
        "",
        "Observational verification only. Graph construction did not consume Gold, retrieval scores, or Test90.",
        "",
    ]
    for check in checks:
        lines.extend(
            [
                f"## {check['instance_id']}",
                "",
                f"- Discussion: {check['discussion']}",
                f"- Relation: `{check['relation']}`",
                f"- Source: `{check['source']}`",
                f"- Target: `{check['target']}`",
                f"- Frozen result: **{check['status']}**",
                f"- Note: {check['note']}",
                "",
            ]
        )
    return "\n".join(lines)


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: str | Path, value: Any) -> None:
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _find_candidates(graph: StructuralGraph, file_path: str, symbol: str) -> list[CandidateIdentity]:
    return sorted(
        identity
        for identity, chunk in graph.nodes.items()
        if chunk.file_path == file_path and chunk.symbol == symbol
    )


def _candidate_label(matches: list[CandidateIdentity]) -> str:
    if not matches:
        return "candidate not present"
    if len(matches) > 1:
        return f"ambiguous candidate matches ({len(matches)})"
    identity = matches[0]
    return f"{identity[0]}::{identity[1]} [{identity[2]}:{identity[3]}-{identity[4]}]"
