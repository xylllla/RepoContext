from __future__ import annotations

import copy
from pathlib import Path

import pytest

from repo_context.evaluation.phase7b import STRUCTURAL_RELATIONS
from repo_context.evaluation.phase7c4 import (
    DEFAULT_INPUT_PATHS,
    EXPECTED_TEST_PATH,
    FROZEN_EVIDENCE_SHA256,
    SELECTED_PARAMETERS,
    build_phase7c4_bundle,
    deterministic_method_fingerprint,
    validate_phase8_protocol_lock,
    verify_frozen_evidence,
)


@pytest.fixture(scope="module")
def bundle() -> dict:
    return build_phase7c4_bundle()


def test_final_selected_configuration_is_g8(bundle: dict):
    manifest = bundle["repocontext_v1_final_manifest"]
    stage2 = manifest["final_method_semantic_configuration"]["stage_2"]
    assert stage2["configuration_id"] == "G8"
    assert stage2["parameters"] == SELECTED_PARAMETERS


def test_final_method_is_full_v1_not_an_ablation(bundle: dict):
    semantic = bundle["repocontext_v1_final_manifest"][
        "final_method_semantic_configuration"
    ]
    assert semantic["variant"] == "V1"
    assert semantic["full_v1"] is True
    assert semantic["stage_2"]["disabled_relations"] == []


def test_all_five_relations_and_fixed_denominator_remain(bundle: dict):
    stage2 = bundle["repocontext_v1_final_manifest"][
        "final_method_semantic_configuration"
    ]["stage_2"]
    assert stage2["relations"] == list(STRUCTURAL_RELATIONS)
    assert stage2["fixed_structural_denominator"] == 5


def test_route_a_does_not_initiate_v2(bundle: dict):
    decision = bundle["method_decision"]
    assert decision["decision"] == "freeze_repocontext_v1"
    assert decision["route"] == "A"
    assert decision["v2_initiated"] is False


def test_phase8_protocol_rejects_tuning_metadata(bundle: dict):
    protocol = copy.deepcopy(bundle["phase8_protocol_lock"])
    protocol["tuning_parameters"] = {"lambda_struct": 0.75}
    with pytest.raises(ValueError, match="prohibited tuning metadata"):
        validate_phase8_protocol_lock(protocol)

    protocol = copy.deepcopy(bundle["phase8_protocol_lock"])
    protocol["test_results_used_for_tuning"] = True
    with pytest.raises(ValueError, match="Invalid locked Phase 8 protocol"):
        validate_phase8_protocol_lock(protocol)


def test_final_method_fingerprint_is_deterministic(bundle: dict):
    manifest = bundle["repocontext_v1_final_manifest"]
    payload = manifest["fingerprint_inputs"]
    expected = manifest["repocontext_v1_method_fingerprint_sha256"]
    assert deterministic_method_fingerprint(payload) == expected
    assert deterministic_method_fingerprint(copy.deepcopy(payload)) == expected
    assert "timestamp" not in str(payload).lower()


def test_phase7c4_builder_does_not_read_test90(monkeypatch: pytest.MonkeyPatch):
    original_read_text = Path.read_text
    observed: list[str] = []

    def guarded_read_text(path: Path, *args, **kwargs):
        normalized = path.as_posix()
        observed.append(normalized)
        if normalized.endswith(EXPECTED_TEST_PATH):
            raise AssertionError("Phase 7C.4 attempted to read Test90")
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", guarded_read_text)
    built = build_phase7c4_bundle(test_path=EXPECTED_TEST_PATH)
    assert built["phase8_protocol_lock"]["test90_accessed"] is False
    assert not any(path.endswith(EXPECTED_TEST_PATH) for path in observed)


def test_frozen_sha_inputs_are_required_and_unchanged(bundle: dict):
    evidence = verify_frozen_evidence(DEFAULT_INPUT_PATHS)
    assert set(evidence) == set(FROZEN_EVIDENCE_SHA256)
    assert {
        key: item["sha256"] for key, item in evidence.items()
    } == FROZEN_EVIDENCE_SHA256
    assert bundle["repocontext_v1_final_manifest"]["frozen_evidence"] == evidence

    missing = dict(DEFAULT_INPUT_PATHS)
    missing.pop("phase7b_spec")
    with pytest.raises(ValueError, match="Missing frozen evidence inputs"):
        verify_frozen_evidence(missing)


def test_dev_results_are_explicitly_dev_only(bundle: dict):
    dev = bundle["dev_evidence"]
    decision = bundle["method_decision"]
    assert dev["scope"] == "DEV30 ONLY"
    assert dev["generalization_claim"] is False
    assert dev["metric_recomputation_performed"] is False
    assert decision["methodological_decision_not_test_result"] is True
    assert decision["evidence_scope"] == "DEV30 ONLY"


def test_phase8_test_path_is_literal_and_not_replaceable():
    with pytest.raises(ValueError, match="Test input must remain"):
        build_phase7c4_bundle(test_path="data/dataset_v1/final/dev.jsonl")
