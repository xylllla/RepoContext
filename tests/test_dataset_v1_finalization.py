from __future__ import annotations

import hashlib
import json
from pathlib import Path

from repo_context.dataset.finalize import (
    DEV_HUMAN_AUDIT_STATUS,
    DEV_REPOSITORIES,
    EXPECTED_DEV_TASKS,
    EXPECTED_SELECTED_TASKS,
    EXPECTED_TEST_TASKS,
    TEST_HUMAN_AUDIT_STATUS,
    TEST_USAGE_POLICY,
    _selected_membership_problems,
    check_dev_audit_refs,
    check_gold_status_invariants,
    check_hash_integrity,
    check_membership_and_split,
    check_provenance_audit_scope,
    check_split_manifest,
    check_test_lock,
    validate_proposed_split,
    validate_selection_summary,
)
from repo_context.dataset.schema import DatasetInstance, GoldSymbol, PatchMetadata

ROOT = Path(__file__).resolve().parents[1]
DATASET_ROOT = ROOT / "data" / "dataset_v1"


def test_dataset_v1_selected_120_membership_summary_is_frozen():
    summary = _read_json(DATASET_ROOT / "selection_summary.json")

    assert validate_selection_summary(summary) == []
    assert summary["selected"] == EXPECTED_SELECTED_TASKS
    assert summary["selected_repository_count"] == 12
    assert max(summary["tasks_per_repository"].values()) <= summary["max_tasks_per_repository"] <= 15
    assert [item["selection_index"] for item in summary["selected_tasks"]] == list(range(1, 121))


def test_dataset_v1_proposed_split_freezes_30_90_repo_disjoint_plan():
    summary = _read_json(DATASET_ROOT / "selection_summary.json")
    split = _read_json(DATASET_ROOT / "proposed_split.json")
    selected_ids = [item["instance_id"] for item in summary["selected_tasks"]]

    assert validate_proposed_split(split, selected_ids) == []
    assert split["dev"]["repositories"] == DEV_REPOSITORIES
    assert split["dev"]["task_count"] == EXPECTED_DEV_TASKS
    assert split["test"]["task_count"] == EXPECTED_TEST_TASKS
    assert split["dev_test_repository_intersection"] == []


def test_membership_check_rejects_duplicate_instance_ids():
    problems = check_membership_and_split(
        ["a", "a", "b"],
        ["a"],
        ["b"],
        {"a": "repo/a", "b": "repo/b"},
        expected_all=3,
        expected_dev=1,
        expected_test=1,
    )

    assert any("duplicate instance_id" in problem for problem in problems)


def test_membership_check_rejects_repo_overlap_between_dev_and_test():
    problems = check_membership_and_split(
        ["a", "b"],
        ["a"],
        ["b"],
        {"a": "repo/shared", "b": "repo/shared"},
        expected_all=2,
        expected_dev=1,
        expected_test=1,
    )

    assert any("repository intersection" in problem for problem in problems)


def test_selected_membership_mutation_is_detected():
    assert _selected_membership_problems(["a", "c"], ["a", "b"]) == [
        "all.jsonl instance_id order/content does not match selected-120 membership"
    ]


def test_gold_status_invariants_require_precise_complete_partial_unavailable_meaning():
    complete = _instance("complete", "complete", symbols=[_symbol()])
    partial = _instance("partial", "partial", symbols=[_symbol()], patch_metadata=PatchMetadata(symbol_unavailable_edits=1))
    unavailable = _instance("unavailable", "unavailable", patch_metadata=PatchMetadata(symbol_unavailable_edits=1))

    assert check_gold_status_invariants([complete, partial, unavailable]) == []

    bad_complete = _instance("bad-complete", "complete", symbols=[], patch_metadata=PatchMetadata(symbol_unavailable_edits=1))
    bad_partial = _instance("bad-partial", "partial", symbols=[_symbol()])
    bad_unavailable = _instance("bad-unavailable", "unavailable", symbols=[_symbol()])

    problems = check_gold_status_invariants([bad_complete, bad_partial, bad_unavailable])

    assert any("complete status without gold symbols" in problem for problem in problems)
    assert any("complete status has missing-symbol evidence" in problem for problem in problems)
    assert any("partial status without missing-symbol evidence" in problem for problem in problems)
    assert any("unavailable status has gold symbols" in problem for problem in problems)


def test_integrity_mismatch_is_detected(tmp_path):
    target = tmp_path / "all.jsonl"
    target.write_text("{}\n", encoding="utf-8")
    integrity = {"files": {"all.jsonl": {"path": str(target), "sha256": "not-the-real-sha"}}}

    problems = check_hash_integrity(tmp_path, integrity)

    assert any("sha256 mismatch for all.jsonl" in problem for problem in problems)


def test_dev_audit_sha_mismatch_is_detected(tmp_path):
    audit_file = tmp_path / "phase6b_dev30_human_gold_audit.md"
    dataset_file = tmp_path / "dataset.jsonl"
    review_file = tmp_path / "review.md"
    precheck_file = tmp_path / "audit_precheck.jsonl"
    for path in (audit_file, dataset_file, review_file, precheck_file):
        path.write_text("stable\n", encoding="utf-8")
    manifest = {
        "dev_human_audit": {
            "artifacts": {
                "phase6b_dev30_human_gold_audit.md": {"path": str(audit_file), "sha256": _sha("changed")},
                "dataset.jsonl": {"path": str(dataset_file), "sha256": _sha_file(dataset_file)},
                "review.md": {"path": str(review_file), "sha256": _sha_file(review_file)},
                "audit_precheck.jsonl": {"path": str(precheck_file), "sha256": _sha_file(precheck_file)},
            }
        }
    }

    problems = check_dev_audit_refs(manifest)

    assert any("dev audit sha mismatch" in problem for problem in problems)


def test_test_lock_policy_is_required():
    valid = {"test_locked_for_method_development": True, "test_usage_policy": TEST_USAGE_POLICY}
    invalid = {"test_locked_for_method_development": False, "test_usage_policy": "free to inspect"}

    assert check_test_lock(valid) == []
    problems = check_test_lock(invalid)
    assert any("test_locked_for_method_development" in problem for problem in problems)
    assert any("test_usage_policy" in problem for problem in problems)


def test_test_provenance_must_not_claim_manual_audit():
    provenance = [
        {"instance_id": "dev-1", "human_audit_status": DEV_HUMAN_AUDIT_STATUS},
        {"instance_id": "test-1", "human_audit_status": DEV_HUMAN_AUDIT_STATUS},
    ]

    problems = check_provenance_audit_scope(provenance, ["dev-1"], ["test-1"])

    assert any(TEST_HUMAN_AUDIT_STATUS in problem for problem in problems)


def test_split_manifest_ids_must_match_split_jsonl_order():
    dev = [_instance("dev-1", "complete", repo="repo/dev", symbols=[_symbol()])]
    test = [_instance("test-1", "complete", repo="repo/test", symbols=[_symbol()])]
    manifest = {
        "status": "frozen_v1",
        "dev_test_repository_intersection": [],
        "task_counts": {"dev": 1, "test": 1},
        "dev_instance_ids": ["dev-1"],
        "test_instance_ids": ["test-2"],
    }

    problems = check_split_manifest(manifest, dev, test)

    assert any("test_instance_ids do not match" in problem for problem in problems)


def test_split_manifest_rejects_stale_nested_proposed_status():
    dev = [_instance("dev-1", "complete", repo="repo/dev", symbols=[_symbol()])]
    test = [_instance("test-1", "complete", repo="repo/test", symbols=[_symbol()])]
    manifest = {
        "status": "frozen_v1",
        "deterministic_split_rule": {"status": "proposed_not_final"},
        "dev_test_repository_intersection": [],
        "task_counts": {"dev": 1, "test": 1},
        "dev_instance_ids": ["dev-1"],
        "test_instance_ids": ["test-1"],
    }

    problems = check_split_manifest(manifest, dev, test)

    assert any("deterministic_split_rule.status" in problem for problem in problems)


def test_dataset_v1_validator_script_does_not_import_retrieval_or_dense():
    content = (ROOT / "scripts" / "validate_dataset_v1.py").read_text(encoding="utf-8")
    finalize = (ROOT / "repo_context" / "dataset" / "finalize.py").read_text(encoding="utf-8")

    for text in (content, finalize):
        for forbidden in (
            "RandomRetriever",
            "PathRetriever",
            "BM25Retriever",
            "DenseRetriever",
            "HybridRetriever",
            "StructureAwareRetriever",
            "repo_context.retrievers",
            "repo_context.dense",
            "repo_context.hybrid",
            "evaluate_methods",
        ):
            assert forbidden not in text


def _instance(
    instance_id: str,
    status: str,
    *,
    repo: str = "owner/repo",
    symbols: list[GoldSymbol] | None = None,
    patch_metadata: PatchMetadata | None = None,
) -> DatasetInstance:
    return DatasetInstance(
        schema_version="0.2",
        instance_id=instance_id,
        source="test",
        repo=repo,
        base_commit="abc123",
        issue_title="",
        problem_statement="Fix behavior",
        query="Fix behavior",
        gold_edit_files=["src/module.py"],
        gold_edit_symbols=symbols or [],
        symbol_gold_status=status,
        patch_metadata=patch_metadata or PatchMetadata(),
    )


def _symbol() -> GoldSymbol:
    return GoldSymbol(
        file="src/module.py",
        symbol="Example.method",
        symbol_type="method",
        start_line=1,
        end_line=3,
    )


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
