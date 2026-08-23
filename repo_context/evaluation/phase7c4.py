from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from repo_context.evaluation.phase7b import (
    STRUCTURAL_DENOMINATOR,
    STRUCTURAL_RELATIONS,
    sha256_file,
)

PHASE = "7C.4"
EXPECTED_TEST_PATH = "data/dataset_v1/final/test.jsonl"
EXPECTED_TEST_TASK_COUNT = 90
SELECTED_CONFIGURATION_ID = "G8"
SELECTED_PARAMETERS = {
    "K_seed": 20,
    "lambda_struct": 0.5,
    "lambda_role": 0.2,
}
FULL_VARIANT = "V1"

DEFAULT_INPUT_PATHS = {
    "phase7a_evidence_manifest": "data/phase7b/phase7a_evidence_manifest.json",
    "phase7b_design": "data/phase7b/repocontext_v1_design.md",
    "phase7b_spec": "data/phase7b/repocontext_v1_spec.json",
    "phase7c1_graph_stats": "data/phase7c1/graph_stats.jsonl",
    "phase7c2_selection_manifest": "data/phase7c2/selection_manifest.json",
    "phase7c3_ablation_manifest": "data/phase7c3/ablation_manifest.json",
    "phase7c3_ablation_results": "data/phase7c3/ablation_results.json",
    "phase7c3_relation_contributions": (
        "data/phase7c3/relation_contribution_summary.json"
    ),
}

FROZEN_EVIDENCE_SHA256 = {
    "phase7a_evidence_manifest": (
        "005c11d7493fbfdd2bd40049363d2d7c6a31ea5da3a4f34c2722ea33720dc483"
    ),
    "phase7b_design": (
        "5bd9aabeaf5afcf6085e6f2f84e5f7a3c9df3742d25ea4ec251929a74147ad21"
    ),
    "phase7b_spec": (
        "3b6f637cebf9778df43c5a9639af8699a317d86c65ca7daa553cbc4581f65aaf"
    ),
    "phase7c1_graph_stats": (
        "952e78fdbf4890a8f6410a5ff85c0838460251bfe29123ebbea18ab5ba9da7a8"
    ),
    "phase7c2_selection_manifest": (
        "840be6d885cac261b3615cc6f6384da5bce49185b1206c81aae6005b1d02f93f"
    ),
    "phase7c3_ablation_manifest": (
        "1efd7cbf344c1361902e930b2c25cda5caf4384b10517bfc6124f22fc38664ca"
    ),
}

DEV_METRICS = {
    "file": ("FileMRR@5", "FileHit@5", "FileRecall@5"),
    "symbol_complete": ("SymbolMRR@5", "SymbolHit@5", "SymbolRecall@5"),
}
DEV_VARIANTS = (
    ("B0", "Frozen Hybrid"),
    ("V1-A", "V1-A Role only"),
    ("V1-B", "V1-B Structure only"),
    ("V1", "Selected V1"),
)


def verify_frozen_evidence(
    input_paths: Mapping[str, str | Path],
) -> dict[str, dict[str, str]]:
    missing_keys = sorted(set(FROZEN_EVIDENCE_SHA256) - set(input_paths))
    if missing_keys:
        raise ValueError(f"Missing frozen evidence inputs: {missing_keys}")

    evidence: dict[str, dict[str, str]] = {}
    mismatches: dict[str, dict[str, str]] = {}
    for key, expected in FROZEN_EVIDENCE_SHA256.items():
        path = Path(input_paths[key])
        if not path.is_file():
            raise FileNotFoundError(f"Missing frozen evidence file: {path}")
        observed = sha256_file(path)
        evidence[key] = {
            "path": path.as_posix(),
            "sha256": observed,
        }
        if observed != expected:
            mismatches[key] = {"expected": expected, "observed": observed}
    if mismatches:
        raise ValueError(f"Frozen evidence SHA-256 mismatch: {mismatches}")
    return evidence


def validate_frozen_state(
    selection_manifest: Mapping[str, Any],
    ablation_manifest: Mapping[str, Any],
) -> None:
    expected_checks = {
        "selection.selected_configuration_id": (
            SELECTED_CONFIGURATION_ID,
            selection_manifest.get("selected_configuration_id"),
        ),
        "selection.selected": (
            SELECTED_PARAMETERS,
            selection_manifest.get("selected"),
        ),
        "selection.test90_accessed": (False, selection_manifest.get("test90_accessed")),
        "ablation.status": (
            "fixed_parameter_ablation_complete",
            ablation_manifest.get("status"),
        ),
        "ablation.selected_configuration_id": (
            SELECTED_CONFIGURATION_ID,
            ablation_manifest.get("selected_configuration_id"),
        ),
        "ablation.selected_parameters": (
            SELECTED_PARAMETERS,
            ablation_manifest.get("selected_parameters"),
        ),
        "ablation.test90_accessed": (False, ablation_manifest.get("test90_accessed")),
        "ablation.v2_designed": (False, ablation_manifest.get("v2_designed")),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in expected_checks.items()
        if observed != expected
    }
    if mismatches:
        raise ValueError(f"Frozen Phase 7C state mismatch: {mismatches}")


def final_method_semantic_configuration() -> dict[str, Any]:
    return {
        "method_id": "repocontext_v1",
        "variant": FULL_VARIANT,
        "full_v1": True,
        "stage_1": {
            "method": "frozen_hybrid_rrf",
            "bm25": {"version": "frozen_v1"},
            "dense": {
                "model_id": "nomic-ai/CodeRankEmbed",
                "revision": "3c4b60807d71f79b43f3c4363786d9493691f8b1",
            },
            "rrf": {"k": 60, "source_depth": 100},
        },
        "stage_2": {
            "configuration_id": SELECTED_CONFIGURATION_ID,
            "parameters": dict(SELECTED_PARAMETERS),
            "relations": list(STRUCTURAL_RELATIONS),
            "disabled_relations": [],
            "fixed_structural_denominator": STRUCTURAL_DENOMINATOR,
            "score": (
                "seed_norm(c) + lambda_struct * structural_support(c) + "
                "lambda_role * role_signal(c) * active(c)"
            ),
            "structural_support": (
                "sum of call, reverse_call, import_module, same_owner, and "
                "same_file support divided by fixed denominator 5"
            ),
            "role_signal": {
                "implementation": 1,
                "test": -1,
                "other/support": 0,
            },
            "role_gating": {
                "status": "unchanged_from_frozen_phase7b_spec",
                "active": "seed_norm(c) > 0 or structural_support(c) > 0",
                "inactive_role_contribution": 0,
                "filtering": False,
            },
            "call_import_resolver": {
                "status": "unchanged_from_frozen_phase7b_spec",
                "call_priority": [
                    "unique matching direct formal method under same owner",
                    "unique matching formal candidate in same file",
                    "unique matching formal candidate in a deterministically resolved repository-local imported module",
                ],
                "ambiguous_or_unresolved": "no edge",
                "repository_global_basename_fallback": False,
                "reverse_call": "exact inversion of accepted call edges",
                "import_module": "deterministic repository-local Python modules/packages only",
                "gold_dependent_resolution": False,
            },
            "propagation": {
                "status": "unchanged_from_frozen_phase7b_spec",
                "hop_count": 1,
                "sources": "top K_seed candidates in frozen Hybrid ranking",
                "recursive": False,
                "degree_normalized": True,
                "per_relation_support_clipped_to_unit_interval": True,
                "gold_used": False,
            },
        },
        "tie_breaking": {
            "status": "unchanged_from_frozen_phase7b_spec",
            "order": [
                "final v1 score descending",
                "frozen Hybrid Stage-1 rank ascending, with missing rank treated as infinity",
                "candidate identity ascending",
            ],
        },
        "candidate_universe": {
            "status": "unchanged_from_frozen_phase7b_spec",
            "definition": "unchanged EvaluationCase RepoIndex; role and structure never remove candidates",
        },
    }


def method_fingerprint_payload(
    semantic_configuration: Mapping[str, Any],
    frozen_evidence: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    required = (
        "phase7b_design",
        "phase7b_spec",
        "phase7c2_selection_manifest",
        "phase7c3_ablation_manifest",
    )
    missing = [key for key in required if key not in frozen_evidence]
    if missing:
        raise ValueError(f"Missing method fingerprint inputs: {missing}")
    return {
        "fingerprint_schema": "repocontext_v1_semantic_fingerprint_v1",
        "final_method_semantic_configuration": dict(semantic_configuration),
        "frozen_input_sha256": {
            key: frozen_evidence[key]["sha256"] for key in required
        },
    }


def deterministic_method_fingerprint(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_final_method_manifest(
    frozen_evidence: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    semantic_configuration = final_method_semantic_configuration()
    fingerprint_inputs = method_fingerprint_payload(
        semantic_configuration,
        frozen_evidence,
    )
    fingerprint = deterministic_method_fingerprint(fingerprint_inputs)
    return {
        "phase": PHASE,
        "status": "repocontext_v1_final_method_frozen",
        "method_id": "repocontext_v1",
        "selected_configuration_id": SELECTED_CONFIGURATION_ID,
        "final_method_semantic_configuration": semantic_configuration,
        "frozen_evidence": dict(frozen_evidence),
        "fingerprint_inputs": fingerprint_inputs,
        "repocontext_v1_method_fingerprint_sha256": fingerprint,
        "test90_accessed": False,
        "v2_initiated": False,
    }


def build_dev_evidence(
    ablation_results: Mapping[str, Any],
    relation_contributions: Mapping[str, Any],
) -> dict[str, Any]:
    variants = {
        item["variant"]: item for item in ablation_results.get("variants", [])
    }
    missing = [variant for variant, _ in DEV_VARIANTS if variant not in variants]
    if missing:
        raise ValueError(f"Missing frozen Dev variants: {missing}")

    rows = []
    for variant, label in DEV_VARIANTS:
        aggregate = variants[variant]["aggregate"]
        rows.append(
            {
                "variant": variant,
                "label": label,
                "file": {
                    metric: aggregate["file"][metric]
                    for metric in DEV_METRICS["file"]
                },
                "symbol_complete": {
                    metric: aggregate["symbol_complete"][metric]
                    for metric in DEV_METRICS["symbol_complete"]
                },
            }
        )

    relations = relation_contributions.get("relations", [])
    observed_relations = [item.get("relation") for item in relations]
    if observed_relations != list(STRUCTURAL_RELATIONS):
        raise ValueError(
            "Frozen relation contribution order/content does not match all five relations."
        )
    return {
        "phase": PHASE,
        "scope": "DEV30 ONLY",
        "generalization_claim": False,
        "dev_task_count": 30,
        "dev_repository_count": 3,
        "complete_symbol_task_count": 21,
        "metric_source": "frozen_phase7c3_aggregate_results",
        "metric_recomputation_performed": False,
        "methods": rows,
        "relation_contribution_sign_convention": relation_contributions[
            "sign_convention"
        ],
        "relation_contributions": relations,
        "test90_accessed": False,
    }


def build_method_decision(
    final_manifest: Mapping[str, Any],
    dev_evidence: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "phase": PHASE,
        "status": "final_method_decision_recorded",
        "decision": "freeze_repocontext_v1",
        "route": "A",
        "v2_initiated": False,
        "methodological_decision_not_test_result": True,
        "evidence_scope": "DEV30 ONLY",
        "reasoning": [
            "V1 outperformed frozen Hybrid on primary Dev metrics.",
            "Role-only produced positive Dev evidence.",
            "Structure-only produced positive MRR and Symbol evidence.",
            "Full Role+Structure produced the strongest overall result.",
            "call, reverse_call, and same_owner had positive MRR contributions.",
            "import_module was neutral on reported Top-5 aggregate Dev metrics.",
            "same_file had a tiny mixed file/symbol MRR effect.",
            "No ablation exposed a sufficiently large and coherent defect to justify a Dev-driven redesign.",
            "Further redesign on Dev30 would increase overfitting risk.",
        ],
        "selected_configuration_id": SELECTED_CONFIGURATION_ID,
        "selected_parameters": dict(SELECTED_PARAMETERS),
        "repocontext_v1_method_fingerprint_sha256": final_manifest[
            "repocontext_v1_method_fingerprint_sha256"
        ],
        "dev_evidence_reference": "data/phase7c4/dev_evidence.json",
        "dev_evidence_scope": dev_evidence["scope"],
        "test90_accessed": False,
    }


def build_dev_limitations() -> dict[str, Any]:
    return {
        "phase": PHASE,
        "scope": "DEV30 ONLY",
        "method_changed_in_response": False,
        "limitations": [
            {
                "id": "L1",
                "statement": "Dev contains 30 tasks.",
                "value": 30,
            },
            {
                "id": "L2",
                "statement": "Dev contains 3 repositories.",
                "value": 3,
            },
            {
                "id": "L3",
                "statement": "Selected G8 lies at the upper boundary of every preregistered parameter dimension.",
                "details": {
                    "K_seed": True,
                    "lambda_struct": True,
                    "lambda_role": True,
                },
            },
            {
                "id": "L4",
                "statement": "import_module is structurally dense but had zero observable effect on current Top-5 aggregate Dev metrics.",
            },
            {
                "id": "L5",
                "statement": "same_file has a tiny mixed file/symbol MRR contribution.",
                "details": {
                    "FileMRR@5": -0.002777777777777768,
                    "SymbolMRR@5": 0.002380952380952317,
                    "sign_convention": "Metric(V1) - Metric(V1-r)",
                },
            },
            {
                "id": "L6",
                "statement": "The static structural graph uses conservative one-hop resolution.",
            },
            {
                "id": "L7",
                "statement": "Some source files are not parseable by the runtime AST grammar, while Phase 7C.1 established 100% formal structural coverage and no Dev Gold intersection.",
                "details": {
                    "formal_structural_coverage": 1.0,
                    "gold_edit_file_intersection_count": 0,
                    "gold_edit_symbol_intersection_count": 0,
                },
            },
            {
                "id": "L8",
                "statement": "Dev results cannot establish generalization.",
            },
        ],
        "test90_accessed": False,
    }


def build_phase8_protocol_lock(
    method_fingerprint: str,
    *,
    test_path: str = EXPECTED_TEST_PATH,
) -> dict[str, Any]:
    normalized_test_path = str(test_path).replace("\\", "/")
    if normalized_test_path != EXPECTED_TEST_PATH:
        raise ValueError(
            f"Phase 8 Test input must remain {EXPECTED_TEST_PATH}; got {test_path}."
        )
    protocol = {
        "phase": "8",
        "status": "locked_before_test_evaluation",
        "test_input": {
            "path": EXPECTED_TEST_PATH,
            "expected_task_count": EXPECTED_TEST_TASK_COUNT,
            "contents_inspected_by_phase7c4": False,
        },
        "final_method": {
            "method_id": "repocontext_v1",
            "variant": FULL_VARIANT,
            "configuration_id": SELECTED_CONFIGURATION_ID,
            "parameters": dict(SELECTED_PARAMETERS),
            "repocontext_v1_method_fingerprint_sha256": method_fingerprint,
        },
        "frozen_reference_methods": [
            {"method_id": "random"},
            {"method_id": "path"},
            {"method_id": "bm25"},
            {"method_id": "dense_coderank"},
            {"method_id": "hybrid_rrf"},
            {"method_id": "repocontext_v0", "evaluation_alias": "structure"},
            {"method_id": "repocontext_v1"},
        ],
        "ablation_evidence": {
            "scope": "DEV30 ONLY",
            "preserved": True,
            "rerun_for_model_selection_on_test": False,
        },
        "test_evaluation_count": "one_final_locked_evaluation_campaign",
        "test_evaluation_campaign_count": 1,
        "tuning_on_test": False,
        "test_results_used_for_tuning": False,
        "method_changes_after_observing_test": False,
        "test90_accessed": False,
    }
    validate_phase8_protocol_lock(protocol)
    return protocol


def validate_phase8_protocol_lock(protocol: Mapping[str, Any]) -> None:
    prohibited_keys = {"tuning_parameters", "parameter_search", "test_selected_config"}
    present = sorted(prohibited_keys.intersection(protocol))
    if present:
        raise ValueError(f"Phase 8 protocol contains prohibited tuning metadata: {present}")
    checks = {
        "tuning_on_test": False,
        "test_results_used_for_tuning": False,
        "method_changes_after_observing_test": False,
        "test90_accessed": False,
    }
    mismatches = {
        key: {"expected": expected, "observed": protocol.get(key)}
        for key, expected in checks.items()
        if protocol.get(key) is not expected
    }
    if protocol.get("test_evaluation_campaign_count") != 1:
        mismatches["test_evaluation_campaign_count"] = {
            "expected": 1,
            "observed": protocol.get("test_evaluation_campaign_count"),
        }
    if mismatches:
        raise ValueError(f"Invalid locked Phase 8 protocol: {mismatches}")


def build_phase7c4_bundle(
    input_paths: Mapping[str, str | Path] | None = None,
    *,
    test_path: str = EXPECTED_TEST_PATH,
) -> dict[str, Any]:
    paths = dict(DEFAULT_INPUT_PATHS if input_paths is None else input_paths)
    frozen_evidence = verify_frozen_evidence(paths)
    selection = _read_json(paths["phase7c2_selection_manifest"])
    ablation_manifest = _read_json(paths["phase7c3_ablation_manifest"])
    validate_frozen_state(selection, ablation_manifest)

    final_manifest = build_final_method_manifest(frozen_evidence)
    dev_evidence = build_dev_evidence(
        _read_json(paths["phase7c3_ablation_results"]),
        _read_json(paths["phase7c3_relation_contributions"]),
    )
    decision = build_method_decision(final_manifest, dev_evidence)
    limitations = build_dev_limitations()
    phase8_protocol = build_phase8_protocol_lock(
        final_manifest["repocontext_v1_method_fingerprint_sha256"],
        test_path=test_path,
    )
    bundle = {
        "method_decision": decision,
        "repocontext_v1_final_manifest": final_manifest,
        "dev_evidence": dev_evidence,
        "dev_limitations": limitations,
        "phase8_protocol_lock": phase8_protocol,
    }
    validate_phase7c4_bundle(bundle)
    return bundle


def validate_phase7c4_bundle(bundle: Mapping[str, Any]) -> None:
    final_manifest = bundle["repocontext_v1_final_manifest"]
    semantic = final_manifest["final_method_semantic_configuration"]
    stage2 = semantic["stage_2"]
    if semantic.get("variant") != FULL_VARIANT or not semantic.get("full_v1"):
        raise ValueError("Final method must be full V1, not an ablation.")
    if stage2.get("configuration_id") != SELECTED_CONFIGURATION_ID:
        raise ValueError("Final method configuration must remain G8.")
    if stage2.get("parameters") != SELECTED_PARAMETERS:
        raise ValueError("Final method parameters differ from frozen G8.")
    if stage2.get("relations") != list(STRUCTURAL_RELATIONS):
        raise ValueError("Final method must retain all five structural relations.")
    if stage2.get("fixed_structural_denominator") != STRUCTURAL_DENOMINATOR:
        raise ValueError("Final method structural denominator must remain 5.")
    if bundle["method_decision"].get("v2_initiated") is not False:
        raise ValueError("Phase 7C.4 Route A must not initiate V2.")
    if bundle["dev_evidence"].get("scope") != "DEV30 ONLY":
        raise ValueError("Frozen Dev evidence must be labeled DEV30 ONLY.")
    validate_phase8_protocol_lock(bundle["phase8_protocol_lock"])

    payload = final_manifest["fingerprint_inputs"]
    observed = final_manifest["repocontext_v1_method_fingerprint_sha256"]
    expected = deterministic_method_fingerprint(payload)
    if observed != expected:
        raise ValueError("RepoContext-v1 method fingerprint mismatch.")


def write_phase7c4_artifacts(
    output_dir: str | Path,
    bundle: Mapping[str, Any],
) -> dict[str, Path]:
    validate_phase7c4_bundle(bundle)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    artifacts = {
        "method_decision": _write_json(
            output / "method_decision.json", bundle["method_decision"]
        ),
        "method_decision_markdown": _write_text(
            output / "method_decision.md", render_method_decision_markdown(bundle)
        ),
        "repocontext_v1_final_manifest": _write_json(
            output / "repocontext_v1_final_manifest.json",
            bundle["repocontext_v1_final_manifest"],
        ),
        "dev_evidence": _write_json(
            output / "dev_evidence.json", bundle["dev_evidence"]
        ),
        "dev_limitations": _write_json(
            output / "dev_limitations.json", bundle["dev_limitations"]
        ),
        "phase8_protocol_lock": _write_json(
            output / "phase8_protocol_lock.json", bundle["phase8_protocol_lock"]
        ),
    }
    return artifacts


def render_method_decision_markdown(bundle: Mapping[str, Any]) -> str:
    decision = bundle["method_decision"]
    dev = bundle["dev_evidence"]
    limitations = bundle["dev_limitations"]
    fingerprint = decision["repocontext_v1_method_fingerprint_sha256"]
    lines = [
        "# RepoContext-v1 Final Method Decision",
        "",
        "**Scope: DEV30 ONLY. This is a methodological decision, not a Test result.**",
        "",
        "## Decision",
        "",
        "- Route: A",
        "- Decision: `freeze_repocontext_v1`",
        "- V2 initiated: `false`",
        "- Final variant: full `V1` with frozen `G8` parameters",
        "",
        "## Reasoning",
        "",
        *[f"- {item}" for item in decision["reasoning"]],
        "",
        "## Frozen Dev Evidence",
        "",
        "| Method | FileMRR@5 | FileHit@5 | FileRecall@5 | SymbolMRR@5 | SymbolHit@5 | SymbolRecall@5 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in dev["methods"]:
        lines.append(
            "| {label} | {fmrr:.6f} | {fhit:.6f} | {frec:.6f} | "
            "{smrr:.6f} | {shit:.6f} | {srec:.6f} |".format(
                label=row["label"],
                fmrr=row["file"]["FileMRR@5"],
                fhit=row["file"]["FileHit@5"],
                frec=row["file"]["FileRecall@5"],
                smrr=row["symbol_complete"]["SymbolMRR@5"],
                shit=row["symbol_complete"]["SymbolHit@5"],
                srec=row["symbol_complete"]["SymbolRecall@5"],
            )
        )
    lines.extend(
        [
            "",
            "Relation contribution sign: `Metric(V1) - Metric(V1-r)`.",
            "",
            "| Relation | FileMRR@5 contribution | SymbolMRR@5 contribution |",
            "|---|---:|---:|",
        ]
    )
    for row in dev["relation_contributions"]:
        lines.append(
            "| {relation} | {file_mrr:.6f} | {symbol_mrr:.6f} |".format(
                relation=row["relation"],
                file_mrr=row["contribution"]["file"]["FileMRR@5"]["value"],
                symbol_mrr=row["contribution"]["symbol_complete"]["SymbolMRR@5"][
                    "value"
                ],
            )
        )
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            *[f"- {item['statement']}" for item in limitations["limitations"]],
            "",
            "## Freeze",
            "",
            f"- Method fingerprint: `{fingerprint}`",
            "- Test90 accessed: `false`",
            "- Phase 8 permits one final locked evaluation campaign and no tuning.",
            "",
        ]
    )
    return "\n".join(lines)


def _read_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Mapping[str, Any]) -> Path:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def _write_text(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8", newline="\n")
    return path
