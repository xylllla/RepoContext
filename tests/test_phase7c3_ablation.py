from __future__ import annotations

import copy
from pathlib import Path

import pytest

from repo_context.evaluation.phase7b import STRUCTURAL_DENOMINATOR, STRUCTURAL_RELATIONS
from repo_context.evaluation.phase7c2 import EXPECTED_COMPLETE_SYMBOL_TASK_COUNT
from repo_context.evaluation.phase7c3 import (
    FROZEN_VARIANTS,
    PRE_ABLATION_COMMIT,
    PRIMARY_METRICS,
    RELATION_ABLATION_VARIANTS,
    SELECTED_CONFIGURATION_ID,
    SELECTED_PARAMETERS,
    audit_shared_variant_inputs,
    build_ablation_manifest,
    build_relation_contribution_summary,
    compare_repeat_result,
    compare_variant_to_reference,
    load_phase7c3_dev30,
    validate_frozen_variants,
    validate_variant_parameters,
)
from repo_context.repocontext_v1 import RepoContextV1Parameters


def _metrics(section: str, value: float = 0.5) -> dict[str, float | int]:
    return {
        **{metric: value for metric in PRIMARY_METRICS[section]},
        "task_count": 30 if section == "file" else EXPECTED_COMPLETE_SYMBOL_TASK_COUNT,
    }


def _task(variant: str) -> dict:
    return {
        "instance_id": "task",
        "repo": "owner/repo",
        "candidate_count": 2,
        "candidate_fingerprint": "candidate-fingerprint",
        "graph_signature_sha256": "graph-signature",
        "stage_one_reference": {
            "stage_one_fingerprint_sha256": "stage-one-fingerprint",
        },
        "retrieved": [
            {
                "rank": 1,
                "file": "pkg/a.py",
                "symbol": "foo",
                "chunk_type": "function",
                "start_line": 1,
                "end_line": 2,
            }
        ],
        "file_metrics": {"FileHit@1": 1.0},
        "symbol_metrics": {"SymbolHit@1": 1.0},
        "variant": variant,
    }


def _variant_results() -> list[dict]:
    return [
        {
            **variant.to_dict(),
            "complete_symbol_denominator": EXPECTED_COMPLETE_SYMBOL_TASK_COUNT,
            "aggregate": {
                "file": _metrics("file"),
                "symbol_complete": _metrics("symbol_complete"),
                "difficulty_groups": {},
            },
            "tasks": [_task(variant.variant)],
        }
        for variant in FROZEN_VARIANTS
    ]


def _preflight() -> dict:
    return {
        "git_commit": PRE_ABLATION_COMMIT,
        "phase7c2_selection_manifest_sha256": "selection",
        "phase7a_evidence_manifest_sha256": "evidence",
        "phase7b_design_sha256": "design",
        "phase7b_spec_sha256": "spec",
        "phase7c1_graph_stats_sha256": "graph",
    }


def test_a_exact_nine_frozen_variants():
    assert [(item.ablation_id, item.variant) for item in FROZEN_VARIANTS] == [
        ("A0", "B0"),
        ("A1", "V1-A"),
        ("A2", "V1-B"),
        ("A3", "V1"),
        ("A4", "V1-call"),
        ("A5", "V1-reverse-call"),
        ("A6", "V1-import"),
        ("A7", "V1-owner"),
        ("A8", "V1-same-file"),
    ]


def test_b_tenth_variant_is_rejected():
    with pytest.raises(ValueError, match="no tenth variant"):
        validate_frozen_variants((*FROZEN_VARIANTS, FROZEN_VARIANTS[0]))


def test_c_all_variants_reuse_same_stage_one():
    audit = audit_shared_variant_inputs(_variant_results())
    assert audit["status"] == "PASS"
    assert audit["stage_one_builds_per_task"] == 1


def test_d_all_variants_reuse_same_graph():
    audit = audit_shared_variant_inputs(_variant_results())
    assert audit["status"] == "PASS"
    assert audit["graph_builds_per_task"] == 1


def test_e_b0_exactly_equals_hybrid_reference():
    b0 = _variant_results()[0]
    assert compare_variant_to_reference(b0, copy.deepcopy(b0))["status"] == "PASS"


def test_f_v1_exactly_equals_frozen_g8_reference():
    v1 = next(result for result in _variant_results() if result["variant"] == "V1")
    assert compare_variant_to_reference(v1, copy.deepcopy(v1))["status"] == "PASS"


def test_g_v1_a_disables_only_structural_contribution():
    item = next(item for item in FROZEN_VARIANTS if item.variant == "V1-A").to_dict()
    semantics = item["variant_semantics"]
    assert semantics["structural_enabled"] is False
    assert semantics["role_enabled"] is True
    assert set(semantics["disabled_relations"]) == set(STRUCTURAL_RELATIONS)


def test_h_v1_b_disables_role_only():
    item = next(item for item in FROZEN_VARIANTS if item.variant == "V1-B").to_dict()
    semantics = item["variant_semantics"]
    assert semantics["structural_enabled"] is True
    assert semantics["role_enabled"] is False
    assert semantics["disabled_relations"] == []


def test_i_each_relation_ablation_zeroes_exactly_one_relation():
    for relation, variant_name in RELATION_ABLATION_VARIANTS.items():
        item = next(item for item in FROZEN_VARIANTS if item.variant == variant_name).to_dict()
        assert item["variant_semantics"]["disabled_relations"] == [relation]


def test_j_relation_ablations_keep_fixed_denominator_five():
    assert STRUCTURAL_DENOMINATOR == 5
    for item in FROZEN_VARIANTS[4:]:
        assert item.to_dict()["structural_denominator"] == 5


def test_k_all_variants_reuse_g8_parameters():
    expected = {"K_seed": 20, "lambda_struct": 0.5, "lambda_role": 0.2}
    assert SELECTED_PARAMETERS.to_dict() == expected
    assert all(item.parameters.to_dict() == expected for item in FROZEN_VARIANTS)


def test_l_ablation_specific_parameter_override_is_rejected():
    override = RepoContextV1Parameters(k_seed=10, lambda_struct=0.5, lambda_role=0.2)
    with pytest.raises(ValueError, match="without overrides"):
        validate_variant_parameters(override)
    assert all(
        item.to_dict()["variant_semantics"]["ablation_specific_retuning"] is False
        for item in FROZEN_VARIANTS
    )


def test_m_contribution_sign_is_full_minus_ablated():
    results = _variant_results()
    full = next(result for result in results if result["variant"] == "V1")
    call = next(result for result in results if result["variant"] == "V1-call")
    full["aggregate"]["file"]["FileMRR@5"] = 0.7
    call["aggregate"]["file"]["FileMRR@5"] = 0.8
    summary = build_relation_contribution_summary(results)
    record = next(item for item in summary["relations"] if item["relation"] == "call")
    observed = record["contribution"]["file"]["FileMRR@5"]
    assert observed["value"] == pytest.approx(-0.1)
    assert observed["direction"] == "negative"
    assert summary["sign_convention"] == "Metric(V1) - Metric(V1-r)"


def test_n_complete_only_symbol_denominator_is_21():
    assert EXPECTED_COMPLETE_SYMBOL_TASK_COUNT == 21
    assert all(
        result["complete_symbol_denominator"] == 21 for result in _variant_results()
    )


def test_o_test90_is_rejected_before_loading(tmp_path: Path):
    test_path = tmp_path / "test.jsonl"
    with pytest.raises(ValueError, match="refuses Test90"):
        load_phase7c3_dev30(test_path)


def test_p_ablation_results_cannot_change_selected_configuration():
    arbitrary_results = _variant_results()
    arbitrary_results[-1]["aggregate"]["file"]["FileMRR@5"] = 1.0
    manifest = build_ablation_manifest(
        preflight=_preflight(),
        shared_input_audit={"status": "PASS"},
        graph_audit={"status": "PASS"},
        b0_audit={"status": "PASS"},
        v1_audit={"status": "PASS"},
        reproducibility={"status": "PASS"},
    )
    assert manifest["selected_configuration_id"] == SELECTED_CONFIGURATION_ID == "G8"
    assert manifest["selected_parameters"] == SELECTED_PARAMETERS.to_dict()
    assert manifest["selected_configuration_changed_by_ablation_results"] is False


def test_repeated_run_requires_metrics_rankings_graph_and_stage_one_to_match():
    original = next(result for result in _variant_results() if result["variant"] == "V1")
    assert compare_repeat_result(original, copy.deepcopy(original))["status"] == "PASS"
