from __future__ import annotations

import hashlib

import pytest

from repo_context.evaluation.phase7b import (
    ABLATION_VARIANTS,
    RelationCandidate,
    TrueCallEvidence,
    build_candidate_role_audit,
    build_evidence_manifest,
    build_signal_scale_audit,
    classify_candidate_role,
    descriptive_statistics,
    extract_true_call_evidence,
    fixed_denominator_structural_support,
    frozen_ablation_semantics,
    gated_role_contribution,
    invert_accepted_call_edges,
    phase7c_grid,
    resolve_conservative_call,
    validate_taxonomy_records,
)


def test_candidate_role_classifier_uses_path_only():
    assert classify_candidate_role("tests/unit/test_api.py") == "test"
    assert classify_candidate_role("test_requests.py") == "test"
    assert classify_candidate_role("docs/examples/demo.py") == "other/support"
    assert classify_candidate_role("requests/help.py") == "other/support"
    assert classify_candidate_role("xarray/util/print_versions.py") == "other/support"
    assert classify_candidate_role("src/package/client.py") == "implementation"


def test_descriptive_statistics_uses_documented_linear_percentiles():
    stats = descriptive_statistics([1, 2, 3, 4])

    assert stats == {
        "count": 4,
        "mean": 2.5,
        "median": 2.5,
        "p25": 1.75,
        "p75": 3.25,
        "max": 4.0,
    }


def test_signal_scale_audit_calculates_effective_type_prior_change():
    decomposition = {
        "bm25": 10.0,
        "path": 0.3,
        "symbol": 0.75,
        "call": 0.35,
        "import": 0.2,
        "dependency": 0.55,
        "compact_bonus": 0.25,
        "pre_prior_score": 11.85,
        "type_prior": 1.15,
    }
    rows = [
        {
            "gold_candidate_score_decompositions": [{"score_decomposition": decomposition}],
            "top_false_positive_score_decompositions": [{"score_decomposition": decomposition}],
        }
    ]

    audit = build_signal_scale_audit(rows)

    expected = 11.85 * 0.15
    assert audit["groups"]["gold_candidates"]["statistics"]["type_prior_effect"]["mean"] == pytest.approx(
        expected
    )


def test_candidate_role_audit_counts_top_false_positives():
    rows = [
        {
            "instance_id": "case",
            "top_false_positive_score_decompositions": [
                _candidate("src/client.py"),
                _candidate("tests/test_client.py"),
                _candidate("docs/example.py"),
            ],
        }
    ]

    audit = build_candidate_role_audit(rows, focus_instance_ids=["case"])

    assert audit["top_false_positive_count"] == 3
    assert audit["counts"] == {"implementation": 1, "test": 1, "other/support": 1}
    assert audit["per_task"][0]["focus_task"] is True


def test_evidence_manifest_records_exact_bytes(tmp_path):
    phase7a = tmp_path / "phase7a"
    phase7a.mkdir()
    artifact = phase7a / "artifact.json"
    artifact.write_bytes(b'{"value": 1}\n')

    manifest = build_evidence_manifest(phase7a, ["artifact.json"], workspace_root=tmp_path)

    record = manifest["files"]["phase7a/artifact.json"]
    assert record["sha256"] == hashlib.sha256(artifact.read_bytes()).hexdigest()
    assert record["size_bytes"] == len(artifact.read_bytes())


def test_taxonomy_validation_allows_unlabeled_counterexample():
    records = [
        {
            "instance_id": "positive-case",
            "human_failure_labels": [],
            "confidence": "low",
            "evidence": {"observations": ["RepoContext improves the file rank."]},
            "notes": "Retained as a counterexample.",
        }
    ]

    validate_taxonomy_records(records)


def test_taxonomy_validation_rejects_unknown_label():
    records = [
        {
            "instance_id": "case",
            "human_failure_labels": ["F9 invented"],
            "confidence": "high",
            "evidence": {"observations": ["Evidence"]},
            "notes": "",
        }
    ]

    with pytest.raises(ValueError, match="Invalid failure labels"):
        validate_taxonomy_records(records)


def test_true_call_evidence_only_uses_ast_call_func():
    evidence = extract_true_call_evidence(
        """
foo
obj.attribute
foo()
self.bar()
module.baz()
"""
    )

    assert [(item.basename, item.qualifier) for item in evidence] == [
        ("foo", None),
        ("bar", "self"),
        ("baz", "module"),
    ]


def test_conservative_call_resolution_rejects_ambiguous_same_file():
    caller = _relation_candidate("caller", "src/a.py", "run")
    candidates = [
        _relation_candidate("first", "src/a.py", "target"),
        _relation_candidate("second", "src/a.py", "target"),
    ]

    resolved = resolve_conservative_call(caller, TrueCallEvidence("target", None, 1), candidates)

    assert resolved is None


def test_conservative_call_resolution_prioritizes_unique_same_owner_method():
    caller = _relation_candidate("caller", "src/a.py", "run", kind="method", owner="Owner")
    owner_method = _relation_candidate("owner", "src/a.py", "target", kind="method", owner="Owner")
    same_file_function = _relation_candidate("function", "src/a.py", "target")

    resolved = resolve_conservative_call(
        caller,
        TrueCallEvidence("target", "self", 1),
        [owner_method, same_file_function],
    )

    assert resolved == owner_method


def test_conservative_call_resolution_has_no_global_basename_fallback():
    caller = _relation_candidate("caller", "src/a.py", "run")
    elsewhere = _relation_candidate("elsewhere", "src/elsewhere.py", "target", module="src.elsewhere")

    resolved = resolve_conservative_call(caller, TrueCallEvidence("target", None, 1), [elsewhere])

    assert resolved is None


def test_conservative_call_resolution_uses_unique_imported_local_module():
    caller = _relation_candidate("caller", "src/a.py", "run")
    imported = _relation_candidate("imported", "src/helpers.py", "target", module="src.helpers")

    resolved = resolve_conservative_call(
        caller,
        TrueCallEvidence("target", "helpers", 1),
        [imported],
        imported_modules=["src.helpers"],
    )

    assert resolved == imported


def test_reverse_call_is_only_inversion_of_accepted_edges():
    accepted = {("caller", "callee"), ("self", "self")}

    assert invert_accepted_call_edges(accepted) == {("callee", "caller")}


def test_structural_support_always_uses_fixed_denominator_five():
    support, components = fixed_denominator_structural_support(
        "candidate",
        {"seed": 1.0},
        {"call": {("seed", "candidate")}},
    )

    assert components["call"] == 1.0
    assert support == pytest.approx(1.0 / 5.0)


def test_disabled_relation_is_zero_without_renormalizing_remaining_relations():
    edges = {
        "call": {("seed", "candidate")},
        "same_file": {("seed", "candidate")},
    }
    enabled, _ = fixed_denominator_structural_support("candidate", {"seed": 1.0}, edges)
    ablated, components = fixed_denominator_structural_support(
        "candidate",
        {"seed": 1.0},
        edges,
        disabled_relations=["call"],
    )

    assert enabled == pytest.approx(2.0 / 5.0)
    assert components["call"] == 0.0
    assert ablated == pytest.approx(1.0 / 5.0)


def test_role_contribution_is_zero_for_inactive_candidate():
    assert gated_role_contribution(
        seed_norm=0.0,
        structural_support=0.0,
        role_signal=1.0,
        lambda_role=0.2,
    ) == 0.0
    assert gated_role_contribution(
        seed_norm=0.1,
        structural_support=0.0,
        role_signal=1.0,
        lambda_role=0.2,
    ) == pytest.approx(0.2)


def test_phase7c_grid_is_exactly_the_frozen_eight_configurations():
    assert phase7c_grid() == [
        {"K_seed": 10, "lambda_struct": 0.25, "lambda_role": 0.1},
        {"K_seed": 10, "lambda_struct": 0.25, "lambda_role": 0.2},
        {"K_seed": 10, "lambda_struct": 0.5, "lambda_role": 0.1},
        {"K_seed": 10, "lambda_struct": 0.5, "lambda_role": 0.2},
        {"K_seed": 20, "lambda_struct": 0.25, "lambda_role": 0.1},
        {"K_seed": 20, "lambda_struct": 0.25, "lambda_role": 0.2},
        {"K_seed": 20, "lambda_struct": 0.5, "lambda_role": 0.1},
        {"K_seed": 20, "lambda_struct": 0.5, "lambda_role": 0.2},
    ]


def test_ablations_reuse_selected_parameters_without_retuning():
    selected = {"K_seed": 20, "lambda_struct": 0.5, "lambda_role": 0.1}

    semantics = [frozen_ablation_semantics(variant, selected) for variant in ABLATION_VARIANTS]

    assert all(item["selected_parameters"] == selected for item in semantics)
    assert all(item["ablation_specific_retuning"] is False for item in semantics)
    assert frozen_ablation_semantics("V1-call", selected)["disabled_relations"] == ["call"]
    assert frozen_ablation_semantics("V1-A", selected)["structural_enabled"] is False
    assert frozen_ablation_semantics("V1-B", selected)["role_enabled"] is False


def _candidate(path: str) -> dict:
    return {
        "rank": 1,
        "file": path,
        "symbol": "symbol",
        "chunk_type": "function",
    }


def _relation_candidate(
    candidate_id: str,
    file_path: str,
    basename: str,
    *,
    kind: str = "function",
    owner: str | None = None,
    module: str | None = None,
) -> RelationCandidate:
    return RelationCandidate(
        candidate_id=candidate_id,
        file_path=file_path,
        basename=basename,
        kind=kind,
        owner=owner,
        module=module,
    )
