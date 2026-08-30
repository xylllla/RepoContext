from __future__ import annotations

import json
from pathlib import Path

import pytest

from repo_context.evaluation.phase8c import (
    EXPECTED_PHASE8B_MANIFEST_SHA256,
    FINAL_METHOD_FINGERPRINT,
    OUTPUT_FILES,
    PERMUTATION_RESAMPLES,
    PRIMARY_METRICS,
    STATISTICAL_SEED,
    build_case_studies,
    exact_mcnemar_test,
    holm_bonferroni,
    metric_pairs,
    paired_bootstrap_interval,
    paired_sign_flip_test,
    percentile,
    read_json,
    validate_phase8b_manifest,
    validate_phase8c_outputs,
)


ROOT = Path(__file__).resolve().parents[1]
PHASE8B = ROOT / "data" / "phase8b"
PHASE8C = ROOT / "data" / "phase8c"


def _row(
    instance_id: str,
    *,
    hybrid_file_rank: int | None,
    v1_file_rank: int | None,
    hybrid_symbol_rank: int | None = None,
    v1_symbol_rank: int | None = None,
    symbol_status: str = "complete",
) -> dict:
    def method(file_rank: int | None, symbol_rank: int | None) -> dict:
        return {
            "gold_file_ranks": [{"file": "src/a.py", "rank": file_rank}],
            "gold_complete_symbol_ranks": [
                {"file": "src/a.py", "symbol": "f", "symbol_type": "function", "rank": symbol_rank}
            ],
            "retrieved": [],
        }

    return {
        "instance_id": instance_id,
        "repo": "owner/repo",
        "symbol_gold_status": symbol_status,
        "difficulty": {"explicit_file": False, "explicit_symbol": False, "multi_file": False},
        "gold_edit_files": ["src/a.py"],
        "gold_edit_symbols": [],
        "methods": {
            "hybrid_rrf": method(hybrid_file_rank, hybrid_symbol_rank),
            "repocontext_v1": method(v1_file_rank, v1_symbol_rank),
        },
    }


def test_a_frozen_phase8b_manifest_verifies_exact_identity() -> None:
    manifest_path = PHASE8B / "evaluation_manifest.json"
    manifest = read_json(manifest_path)
    result = validate_phase8b_manifest(
        manifest,
        manifest_sha256=EXPECTED_PHASE8B_MANIFEST_SHA256,
    )
    assert result["status"] == "PASS"
    assert result["final_method_fingerprint"] == FINAL_METHOD_FINGERPRINT


def test_b_phase8b_manifest_rejects_tuning_or_v2() -> None:
    manifest = read_json(PHASE8B / "evaluation_manifest.json")
    manifest["test_results_used_for_tuning"] = True
    with pytest.raises(ValueError, match="test_results_used_for_tuning"):
        validate_phase8b_manifest(
            manifest,
            manifest_sha256=EXPECTED_PHASE8B_MANIFEST_SHA256,
        )


def test_c_percentile_uses_frozen_linear_interpolation() -> None:
    assert percentile([0.0, 10.0], 0.25) == pytest.approx(2.5)
    assert percentile([3.0], 0.975) == 3.0


def test_d_paired_bootstrap_is_deterministic_and_paired() -> None:
    first = paired_bootstrap_interval([0.0, 0.5, 1.0], [0.25, 0.75, 1.25], resamples=500)
    second = paired_bootstrap_interval([0.0, 0.5, 1.0], [0.25, 0.75, 1.25], resamples=500)
    assert first == second
    assert first["mean_paired_delta"] == pytest.approx(0.25)
    assert first["ci_lower"] == pytest.approx(0.25)
    assert first["ci_upper"] == pytest.approx(0.25)


def test_e_exact_mcnemar_reports_frozen_discordance() -> None:
    result = exact_mcnemar_test([0] * 20, [1] * 20)
    assert result["hybrid_miss_to_v1_hit"] == 20
    assert result["hybrid_hit_to_v1_miss"] == 0
    assert result["raw_p_value"] == pytest.approx(1.9073486328125e-6)


def test_f_paired_sign_flip_is_fixed_seed_and_two_sided() -> None:
    first = paired_sign_flip_test([0.0, 0.5], [0.0, 0.5], permutations=500)
    second = paired_sign_flip_test([0.0, 0.5], [0.0, 0.5], permutations=500)
    assert first == second
    assert first["raw_p_value"] == 1.0
    assert first["seed"] == STATISTICAL_SEED


def test_g_holm_bonferroni_is_monotone() -> None:
    result = holm_bonferroni({"a": 0.001, "b": 0.02, "c": 0.03})
    assert result["a"]["holm_adjusted_p_value"] == pytest.approx(0.003)
    assert result["b"]["holm_adjusted_p_value"] == pytest.approx(0.04)
    assert result["c"]["holm_adjusted_p_value"] == pytest.approx(0.04)


def test_h_symbol_pairs_use_complete_only_denominator() -> None:
    complete_row = {
            "symbol_gold_status": "complete",
            "methods": {
                "hybrid_rrf": {"symbol_metrics": {"SymbolMRR@5": 0.0}},
                "repocontext_v1": {"symbol_metrics": {"SymbolMRR@5": 1.0}},
            },
        }
    partial_row = {
            "symbol_gold_status": "partial",
            "methods": {
                "hybrid_rrf": {"symbol_metrics": {"SymbolMRR@5": 1.0}},
                "repocontext_v1": {"symbol_metrics": {"SymbolMRR@5": 0.0}},
            },
        }
    rows = [complete_row for _ in range(66)] + [partial_row]
    spec = next(item for item in PRIMARY_METRICS if item.metric == "SymbolMRR@5")
    hybrid, v1 = metric_pairs(rows, spec)
    assert len(hybrid) == len(v1) == 66
    assert hybrid == [0.0] * 66
    assert v1 == [1.0] * 66


def test_i_case_studies_include_all_regressions_and_fixed_examples() -> None:
    rows = [
        _row("regress", hybrid_file_rank=1, v1_file_rank=None, hybrid_symbol_rank=1, v1_symbol_rank=None),
        _row("improve", hybrid_file_rank=None, v1_file_rank=1, hybrid_symbol_rank=None, v1_symbol_rank=1),
        _row("both-miss", hybrid_file_rank=None, v1_file_rank=None),
    ]
    cases = build_case_studies(rows)
    categories = [case["category"] for case in cases]
    assert categories.count("A_all_file_rank_regressions") == 1
    assert categories.count("B_all_complete_symbol_rank_regressions") == 1
    assert categories.count("C_top5_file_rank_improvements") == 1
    assert categories.count("D_up_to5_hybrid_miss5_to_v1_hit5") == 1
    assert categories.count("E_up_to5_persistent_both_miss5") == 1


def test_j_production_protocol_is_exactly_frozen() -> None:
    assert len(PRIMARY_METRICS) == 6
    assert PERMUTATION_RESAMPLES == 100_000
    assert STATISTICAL_SEED == 20_260_825


def test_k_phase8c_artifacts_are_complete_and_valid() -> None:
    validate_phase8c_outputs(PHASE8C)
    assert {path.name for path in PHASE8C.iterdir() if path.is_file()} == set(OUTPUT_FILES)
    manifest = json.loads((PHASE8C / "final_evidence_manifest.json").read_text(encoding="utf-8"))
    assert manifest["retrieval_rerun"] is False
    assert manifest["test_ranking_regenerated"] is False
    assert manifest["test_results_used_for_tuning"] is False
    claims = (PHASE8C / "final_claims.md").read_text(encoding="utf-8")
    assert "Higher on Test90" in claims
    assert "Consistent improvement" in claims
    assert "Statistically significant improvement" in claims


def test_l_phase8c_module_has_no_retriever_dependency() -> None:
    source = (ROOT / "repo_context" / "evaluation" / "phase8c.py").read_text(encoding="utf-8")
    assert "repo_context.retrievers" not in source
    assert "run_phase8b_test90" not in source
    assert "prepare_evaluation_case" not in source
