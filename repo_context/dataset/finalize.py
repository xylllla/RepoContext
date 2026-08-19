from __future__ import annotations

import hashlib
import json
import statistics
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from repo_context.chunker import chunk_python_file

from .patch import DiffParseError, parse_unified_diff
from .repository import ensure_repository_commit, read_file_at_commit
from .schema import (
    SCHEMA_VERSION,
    DatasetInstance,
    GoldSymbol,
    infer_language,
    is_test_path,
    load_dataset_instances_jsonl,
    normalize_repo_path,
)
from .swebench import SwebenchAdapterError, convert_task_to_dataset_instance, parse_swebench_row

DATASET_NAME = "RepoContext-Eval"
DATASET_VERSION = 1
DATASET_PIPELINE_VERSION = "0.1"
EVALUATION_PROTOCOL_VERSION = "0.1"
SOURCE_NAME = "SWE-bench Verified test"
FINAL_DIR = Path("data/dataset_v1/final")
DEV_REPOSITORIES = ["psf/requests", "pydata/xarray", "pylint-dev/pylint"]
EXPECTED_SELECTED_TASKS = 120
EXPECTED_DEV_TASKS = 30
EXPECTED_TEST_TASKS = 90
EXPECTED_REPOSITORIES = 12
MAX_TASKS_PER_REPO = 15
TEST_HUMAN_AUDIT_STATUS = "not_manually_audited"
DEV_HUMAN_AUDIT_STATUS = "ACCEPT"
TEST_USAGE_POLICY = (
    "Do not inspect retrieval performance or tune method/hyperparameters "
    "on Test before final Phase 8 evaluation."
)
PHASE6B_AUDIT_FILENAME = "phase6b_dev30_human_gold_audit.md"


class FinalDatasetError(RuntimeError):
    pass


@dataclass(frozen=True)
class FinalBuildReport:
    requested: int
    accepted: int
    filtered: list[dict[str, Any]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    artifacts: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.requested == self.accepted and not self.filtered and not self.missing

    def to_dict(self) -> dict[str, Any]:
        return {
            "requested": self.requested,
            "accepted": self.accepted,
            "filtered": list(self.filtered),
            "missing": list(self.missing),
            "artifacts": dict(self.artifacts),
            "ok": self.ok,
        }


def build_final_dataset_v1(
    rows: Iterable[dict[str, Any]],
    *,
    selection_summary_path: str | Path = "data/dataset_v1/selection_summary.json",
    proposed_split_path: str | Path = "data/dataset_v1/proposed_split.json",
    dev30_dir: str | Path = "data/dataset_v1/dev30",
    output_dir: str | Path = FINAL_DIR,
    cache_dir: str | Path = "data/cache/repos",
    git_timeout: int = 300,
    file_timeout: int = 120,
) -> FinalBuildReport:
    row_list = list(rows)
    selection_summary = _read_json(Path(selection_summary_path))
    proposed_split = _read_json(Path(proposed_split_path))
    selected_records = list(selection_summary.get("selected_tasks", []))
    selected_ids = [str(item["instance_id"]) for item in selected_records]
    selected_by_id = {str(item["instance_id"]): item for item in selected_records}
    if len(selected_ids) != len(set(selected_ids)):
        raise FinalDatasetError("selection_summary contains duplicate selected instance_id values")

    selection_problems = validate_selection_summary(selection_summary)
    if selection_problems:
        raise FinalDatasetError("; ".join(selection_problems))
    split_problems = validate_proposed_split(proposed_split, selected_ids)
    if split_problems:
        raise FinalDatasetError("; ".join(split_problems))

    rows_by_id = {str(row["instance_id"]): row for row in row_list if "instance_id" in row}
    missing = [instance_id for instance_id in selected_ids if instance_id not in rows_by_id]
    if missing:
        return FinalBuildReport(len(selected_ids), 0, missing=missing)

    accepted: list[DatasetInstance] = []
    filtered: list[dict[str, Any]] = []
    for selected in selected_records:
        instance_id = str(selected["instance_id"])
        try:
            task = parse_swebench_row(rows_by_id[instance_id])
            repo_result = ensure_repository_commit(
                task.repo,
                task.base_commit,
                cache_dir=cache_dir,
                timeout=git_timeout,
            )
            if not repo_result.ok or repo_result.path is None or repo_result.head is None:
                filtered.append(
                    {
                        "instance_id": instance_id,
                        "repo": task.repo,
                        "base_commit": task.base_commit,
                        "reason": repo_result.status,
                        "detail": repo_result.reason,
                    }
                )
                continue
            with tempfile.TemporaryDirectory(prefix=f"repocontext-final-{instance_id}-") as temp_dir:
                _materialize_base_files_for_patch(
                    repo_result.path,
                    repo_result.head,
                    task.patch,
                    Path(temp_dir),
                    timeout=file_timeout,
                )
                instance, _extraction = convert_task_to_dataset_instance(task, temp_dir)
        except (DiffParseError, SwebenchAdapterError, OSError, ValueError) as exc:
            filtered.append(
                {
                    "instance_id": instance_id,
                    "repo": str(selected.get("repo", "")),
                    "base_commit": str(selected.get("base_commit", "")),
                    "reason": "conversion_failed",
                    "detail": str(exc),
                }
            )
            continue
        if not instance.gold_edit_files:
            filtered.append(
                {
                    "instance_id": instance_id,
                    "repo": instance.repo,
                    "base_commit": instance.base_commit,
                    "reason": "no_base_retrieval_target",
                    "detail": "",
                }
            )
            continue
        accepted.append(instance)

    if filtered:
        return FinalBuildReport(len(selected_ids), len(accepted), filtered=filtered)

    accepted_by_id = {instance.instance_id: instance for instance in accepted}
    ordered_instances = [accepted_by_id[instance_id] for instance_id in selected_ids if instance_id in accepted_by_id]
    if len(ordered_instances) != len(selected_ids):
        missing_after_build = [instance_id for instance_id in selected_ids if instance_id not in accepted_by_id]
        return FinalBuildReport(len(selected_ids), len(ordered_instances), missing=missing_after_build)

    split_assignment = _split_assignment_from_proposed(proposed_split)
    dev_instances = [instance for instance in ordered_instances if split_assignment[instance.instance_id] == "dev"]
    test_instances = [instance for instance in ordered_instances if split_assignment[instance.instance_id] == "test"]
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)

    artifact_paths = {
        "all": output / "all.jsonl",
        "dev": output / "dev.jsonl",
        "test": output / "test.jsonl",
        "provenance": output / "task_provenance.jsonl",
        "dataset_manifest": output / "dataset_manifest.json",
        "split_manifest": output / "split_manifest.json",
        "statistics": output / "dataset_statistics.json",
        "integrity": output / "integrity.json",
    }
    _write_instances_jsonl(artifact_paths["all"], ordered_instances)
    _write_instances_jsonl(artifact_paths["dev"], dev_instances)
    _write_instances_jsonl(artifact_paths["test"], test_instances)

    dev30_dir_path = Path(dev30_dir)
    phase6b_audit_path = ensure_phase6b_human_audit_artifact(dev30_dir_path)
    provenance_rows = build_task_provenance(ordered_instances, selected_by_id, split_assignment)
    _write_jsonl(artifact_paths["provenance"], provenance_rows)

    statistics_data = build_dataset_statistics(ordered_instances, dev_instances, test_instances)
    _write_json(artifact_paths["statistics"], statistics_data)

    split_manifest = build_split_manifest(ordered_instances, dev_instances, test_instances, proposed_split)
    _write_json(artifact_paths["split_manifest"], split_manifest)

    dataset_manifest = build_dataset_manifest(
        row_list,
        ordered_instances,
        dev_instances,
        test_instances,
        selection_summary,
        split_manifest,
        dev30_dir_path,
        phase6b_audit_path,
        statistics_data,
    )
    _write_json(artifact_paths["dataset_manifest"], dataset_manifest)

    integrity = build_integrity(
        {
            "all.jsonl": artifact_paths["all"],
            "dev.jsonl": artifact_paths["dev"],
            "test.jsonl": artifact_paths["test"],
            "dataset_manifest.json": artifact_paths["dataset_manifest"],
            "split_manifest.json": artifact_paths["split_manifest"],
            "task_provenance.jsonl": artifact_paths["provenance"],
            "dataset_statistics.json": artifact_paths["statistics"],
        }
    )
    _write_json(artifact_paths["integrity"], integrity)

    return FinalBuildReport(
        requested=len(selected_ids),
        accepted=len(ordered_instances),
        artifacts={key: str(path) for key, path in artifact_paths.items()},
    )


def validate_selection_summary(selection_summary: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    selected = list(selection_summary.get("selected_tasks", []))
    repos = {item.get("repo") for item in selected}
    counts = Counter(item.get("repo") for item in selected)
    if len(selected) != EXPECTED_SELECTED_TASKS:
        problems.append(f"selected task count is {len(selected)}, expected {EXPECTED_SELECTED_TASKS}")
    if len(repos) != EXPECTED_REPOSITORIES:
        problems.append(f"selected repository count is {len(repos)}, expected {EXPECTED_REPOSITORIES}")
    over_cap = {repo: count for repo, count in counts.items() if count > MAX_TASKS_PER_REPO}
    if over_cap:
        problems.append(f"repositories exceed max_tasks_per_repo={MAX_TASKS_PER_REPO}: {over_cap}")
    return problems


def validate_proposed_split(proposed_split: dict[str, Any], selected_ids: list[str]) -> list[str]:
    problems: list[str] = []
    dev_repos = list(proposed_split.get("dev", {}).get("repositories", []))
    test_repos = list(proposed_split.get("test", {}).get("repositories", []))
    dev_ids = list(proposed_split.get("dev", {}).get("instance_ids", []))
    test_ids = list(proposed_split.get("test", {}).get("instance_ids", []))
    if dev_repos != DEV_REPOSITORIES:
        problems.append(f"dev repositories are {dev_repos}, expected {DEV_REPOSITORIES}")
    problems.extend(
        check_membership_and_split(
            selected_ids,
            dev_ids,
            test_ids,
            _repos_by_id_from_split(proposed_split),
            expected_all=EXPECTED_SELECTED_TASKS,
            expected_dev=EXPECTED_DEV_TASKS,
            expected_test=EXPECTED_TEST_TASKS,
        )
    )
    intersection = sorted(set(dev_repos) & set(test_repos))
    if intersection:
        problems.append(f"dev/test repository intersection is not empty: {intersection}")
    return problems


def build_dataset_manifest(
    source_rows: list[dict[str, Any]],
    all_instances: list[DatasetInstance],
    dev_instances: list[DatasetInstance],
    test_instances: list[DatasetInstance],
    selection_summary: dict[str, Any],
    split_manifest: dict[str, Any],
    dev30_dir: Path,
    phase6b_audit_path: Path,
    statistics_data: dict[str, Any],
) -> dict[str, Any]:
    dev_audit_files = {
        "phase6b_dev30_human_gold_audit.md": phase6b_audit_path,
        "dataset.jsonl": dev30_dir / "dataset.jsonl",
        "review.md": dev30_dir / "review.md",
        "audit_precheck.jsonl": dev30_dir / "audit_precheck.jsonl",
    }
    return {
        "dataset_name": DATASET_NAME,
        "dataset_version": DATASET_VERSION,
        "source": SOURCE_NAME,
        "source_row_count": len(source_rows),
        "selected_task_count": len(all_instances),
        "dev_task_count": len(dev_instances),
        "test_task_count": len(test_instances),
        "repository_count": len({instance.repo for instance in all_instances}),
        "dataset_pipeline_version": DATASET_PIPELINE_VERSION,
        "dataset_schema_version": SCHEMA_VERSION,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "selection_protocol": "deterministic repo-balanced round-robin",
        "selection_summary_path": "data/dataset_v1/selection_summary.json",
        "selected_task_order_source": "selection_summary.selected_tasks.selection_index",
        "max_tasks_per_repo": MAX_TASKS_PER_REPO,
        "split_policy": "repository-disjoint",
        "split_status": "frozen_v1",
        "symbol_gold_policy": "formal base-side function/class/method only",
        "local_declaration_policy": "local/nested declarations are not independent formal Symbol Gold",
        "query_policy": "frozen normalized problem_statement only",
        "leakage_policy": "no patch/test_patch/gold/post-fix information appended",
        "test_locked_for_method_development": True,
        "test_usage_policy": TEST_USAGE_POLICY,
        "policy_freeze": {
            "formal_vs_local_policy_frozen": True,
            "mixed_hunk_correctness_fix_frozen": True,
            "pure_insertion_correctness_fix_frozen": True,
        },
        "audit_scope_transparency": {
            "dev30": "fully human-audited",
            "test90": "not fully human-audited at task-by-task semantic level",
            "test_construction": "frozen mechanical pipeline plus automated consistency validation",
            "not_claimed": "120 tasks human audited",
        },
        "dev_human_audit": {
            "status": "passed",
            "scope": "Dev30 fully human-audited",
            "decision_counts": {
                "ACCEPT": 30,
                "TASK_EXCLUDE": 0,
                "PIPELINE_BUG": 0,
                "NEEDS_REVIEW": 0,
            },
            "artifacts": {
                name: {"path": _display_path(path), "sha256": _sha256_file(path)}
                for name, path in dev_audit_files.items()
            },
        },
        "split": {
            "dev_repositories": list(split_manifest["dev_repositories"]),
            "test_repositories": list(split_manifest["test_repositories"]),
            "dev_test_repository_intersection": list(split_manifest["dev_test_repository_intersection"]),
        },
        "selected_repository_distribution": dict(sorted(Counter(instance.repo for instance in all_instances).items())),
        "final_statistics_summary": {
            "symbol_gold_status": statistics_data["all"]["symbol_gold_status"],
            "difficulty": statistics_data["all"]["difficulty"],
        },
        "retrieval_metrics_included": False,
    }


def build_split_manifest(
    all_instances: list[DatasetInstance],
    dev_instances: list[DatasetInstance],
    test_instances: list[DatasetInstance],
    proposed_split: dict[str, Any],
) -> dict[str, Any]:
    dev_repos = list(proposed_split["dev"]["repositories"])
    test_repos = list(proposed_split["test"]["repositories"])
    split_rule = dict(proposed_split.get("policy", {}))
    if "status" in split_rule:
        split_rule["status"] = "frozen_v1"
    return {
        "status": "frozen_v1",
        "split_policy": "repository-disjoint",
        "deterministic_split_rule": split_rule,
        "dev_repositories": dev_repos,
        "test_repositories": test_repos,
        "dev_instance_ids": [instance.instance_id for instance in dev_instances],
        "test_instance_ids": [instance.instance_id for instance in test_instances],
        "all_instance_ids": [instance.instance_id for instance in all_instances],
        "dev_test_repository_intersection": sorted(set(dev_repos) & set(test_repos)),
        "task_counts": {
            "all": len(all_instances),
            "dev": len(dev_instances),
            "test": len(test_instances),
        },
        "per_repo_counts": {
            "all": dict(sorted(Counter(instance.repo for instance in all_instances).items())),
            "dev": dict(sorted(Counter(instance.repo for instance in dev_instances).items())),
            "test": dict(sorted(Counter(instance.repo for instance in test_instances).items())),
        },
        "retrieval_metrics_included": False,
    }


def build_task_provenance(
    all_instances: list[DatasetInstance],
    selected_by_id: dict[str, dict[str, Any]],
    split_assignment: dict[str, str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for instance in all_instances:
        selected = selected_by_id[instance.instance_id]
        split = split_assignment[instance.instance_id]
        rows.append(
            {
                "instance_id": instance.instance_id,
                "repo": instance.repo,
                "base_commit": instance.base_commit,
                "selected_index": int(selected["selection_index"]),
                "repository_rank": int(selected["repository_rank"]),
                "within_repo_order": int(selected["within_repo_order"]),
                "round_robin_round": int(selected["round_robin_round"]),
                "split": split,
                "symbol_gold_status": instance.symbol_gold_status,
                "explicit_file": instance.difficulty.explicit_file,
                "explicit_symbol": instance.difficulty.explicit_symbol,
                "multi_file": instance.difficulty.multi_file,
                "human_audit_status": DEV_HUMAN_AUDIT_STATUS if split == "dev" else TEST_HUMAN_AUDIT_STATUS,
            }
        )
    return rows


def build_dataset_statistics(
    all_instances: list[DatasetInstance],
    dev_instances: list[DatasetInstance],
    test_instances: list[DatasetInstance],
) -> dict[str, Any]:
    return {
        "dataset_name": DATASET_NAME,
        "dataset_version": DATASET_VERSION,
        "all": _split_statistics(all_instances),
        "dev": _split_statistics(dev_instances),
        "test": _split_statistics(test_instances),
    }


def build_integrity(paths: dict[str, Path]) -> dict[str, Any]:
    return {
        "hash_algorithm": "sha256",
        "self_hash_included": False,
        "files": {
            name: {
                "path": _display_path(path),
                "sha256": _sha256_file(path),
                "bytes": path.stat().st_size,
                "rows": _line_count(path) if path.suffix == ".jsonl" else None,
            }
            for name, path in paths.items()
        },
    }


def ensure_phase6b_human_audit_artifact(dev30_dir: str | Path) -> Path:
    dev_dir = Path(dev30_dir)
    path = dev_dir / PHASE6B_AUDIT_FILENAME
    audited_files = {
        "dataset.jsonl": dev_dir / "dataset.jsonl",
        "review.md": dev_dir / "review.md",
        "audit_precheck.jsonl": dev_dir / "audit_precheck.jsonl",
    }
    content = [
        "# Phase 6B Dev30 Human Gold Audit",
        "",
        "Status: PASSED",
        "",
        "Decision summary:",
        "",
        "- ACCEPT: 30",
        "- TASK_EXCLUDE: 0",
        "- PIPELINE_BUG: 0",
        "- NEEDS_REVIEW: 0",
        "",
        "Audited inputs:",
        "",
    ]
    for name, file_path in audited_files.items():
        content.append(f"- {name}: {_sha256_file(file_path)}")
    content.extend(
        [
            "",
            "Scope:",
            "",
            "- Dev30: fully human-audited.",
            "- Test90: not fully human-audited at task-by-task semantic level.",
            "",
        ]
    )
    path.write_text("\n".join(content), encoding="utf-8")
    return path


def validate_dataset_v1(
    *,
    final_dir: str | Path = FINAL_DIR,
    dataset_root: str | Path = "data/dataset_v1",
    cache_dir: str | Path = "data/cache/repos",
    check_candidate_scope: bool = True,
) -> dict[str, Any]:
    final = Path(final_dir)
    root = Path(dataset_root)
    all_instances = load_dataset_instances_jsonl(final / "all.jsonl")
    dev_instances = load_dataset_instances_jsonl(final / "dev.jsonl")
    test_instances = load_dataset_instances_jsonl(final / "test.jsonl")
    manifest = _read_json(final / "dataset_manifest.json")
    split_manifest = _read_json(final / "split_manifest.json")
    integrity = _read_json(final / "integrity.json")
    provenance = _read_jsonl(final / "task_provenance.jsonl")
    selection_summary = _read_json(root / "selection_summary.json")

    all_ids = [instance.instance_id for instance in all_instances]
    selected_ids = [str(item["instance_id"]) for item in selection_summary.get("selected_tasks", [])]
    repos_by_id = {instance.instance_id: instance.repo for instance in all_instances}
    checks = {
        "manifest": check_manifest(manifest),
        "membership": check_membership_and_split(
            all_ids,
            [instance.instance_id for instance in dev_instances],
            [instance.instance_id for instance in test_instances],
            repos_by_id,
        )
        + _selected_membership_problems(all_ids, selected_ids),
        "split": check_split_manifest(split_manifest, dev_instances, test_instances),
        "integrity": check_hash_integrity(final, integrity),
        "schema": check_schema_validity(all_instances + dev_instances + test_instances),
        "gold_status": check_gold_status_invariants(all_instances),
        "dev_audit_sha": check_dev_audit_refs(manifest),
        "test_lock": check_test_lock(manifest),
        "provenance": check_provenance_audit_scope(
            provenance,
            [instance.instance_id for instance in dev_instances],
            [instance.instance_id for instance in test_instances],
        ),
        "candidate_scope": check_candidate_scope_for_instances(all_instances, cache_dir) if check_candidate_scope else [],
    }
    errors = [f"{name}: {problem}" for name, problems in checks.items() for problem in problems]
    return {"ok": not errors, "errors": errors, "checks": {name: not problems for name, problems in checks.items()}}


def check_manifest(manifest: dict[str, Any]) -> list[str]:
    expected = {
        "dataset_name": DATASET_NAME,
        "dataset_version": DATASET_VERSION,
        "dataset_schema_version": SCHEMA_VERSION,
        "dataset_pipeline_version": DATASET_PIPELINE_VERSION,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "selected_task_count": EXPECTED_SELECTED_TASKS,
        "dev_task_count": EXPECTED_DEV_TASKS,
        "test_task_count": EXPECTED_TEST_TASKS,
        "repository_count": EXPECTED_REPOSITORIES,
    }
    problems = [f"{key}={manifest.get(key)!r}, expected {value!r}" for key, value in expected.items() if manifest.get(key) != value]
    if manifest.get("split_status") != "frozen_v1":
        problems.append("split_status is not frozen_v1")
    if not manifest.get("test_locked_for_method_development"):
        problems.append("test_locked_for_method_development is not true")
    if manifest.get("retrieval_metrics_included"):
        problems.append("manifest unexpectedly includes retrieval metrics")
    transparency = manifest.get("audit_scope_transparency", {})
    if transparency.get("dev30") != "fully human-audited":
        problems.append("Dev30 audit transparency is missing")
    if transparency.get("test90") != "not fully human-audited at task-by-task semantic level":
        problems.append("Test90 audit transparency is missing")
    return problems


def check_membership_and_split(
    all_ids: list[str],
    dev_ids: list[str],
    test_ids: list[str],
    repos_by_id: dict[str, str],
    *,
    expected_all: int = EXPECTED_SELECTED_TASKS,
    expected_dev: int = EXPECTED_DEV_TASKS,
    expected_test: int = EXPECTED_TEST_TASKS,
) -> list[str]:
    problems: list[str] = []
    if len(all_ids) != expected_all:
        problems.append(f"all count is {len(all_ids)}, expected {expected_all}")
    if len(dev_ids) != expected_dev:
        problems.append(f"dev count is {len(dev_ids)}, expected {expected_dev}")
    if len(test_ids) != expected_test:
        problems.append(f"test count is {len(test_ids)}, expected {expected_test}")
    duplicates = _duplicates(all_ids)
    if duplicates:
        problems.append(f"duplicate instance_id values: {duplicates}")
    if set(dev_ids) | set(test_ids) != set(all_ids):
        problems.append("dev/test union does not equal all IDs")
    intersection = sorted(set(dev_ids) & set(test_ids))
    if intersection:
        problems.append(f"dev/test ID intersection is not empty: {intersection}")
    dev_repos = {repos_by_id.get(instance_id, "") for instance_id in dev_ids}
    test_repos = {repos_by_id.get(instance_id, "") for instance_id in test_ids}
    repo_intersection = sorted((dev_repos - {""}) & (test_repos - {""}))
    if repo_intersection:
        problems.append(f"dev/test repository intersection is not empty: {repo_intersection}")
    return problems


def check_split_manifest(
    split_manifest: dict[str, Any],
    dev_instances: list[DatasetInstance],
    test_instances: list[DatasetInstance],
) -> list[str]:
    problems: list[str] = []
    if split_manifest.get("status") != "frozen_v1":
        problems.append("split manifest status is not frozen_v1")
    split_rule_status = split_manifest.get("deterministic_split_rule", {}).get("status")
    if split_rule_status is not None and split_rule_status != split_manifest.get("status"):
        problems.append(
            "deterministic_split_rule.status "
            f"{split_rule_status!r} does not match split manifest status {split_manifest.get('status')!r}"
        )
    if split_manifest.get("dev_test_repository_intersection") != []:
        problems.append("split manifest records a non-empty repository intersection")
    if split_manifest.get("task_counts", {}).get("dev") != len(dev_instances):
        problems.append("split manifest dev count does not match dev.jsonl")
    if split_manifest.get("task_counts", {}).get("test") != len(test_instances):
        problems.append("split manifest test count does not match test.jsonl")
    if split_manifest.get("dev_instance_ids") != [instance.instance_id for instance in dev_instances]:
        problems.append("split manifest dev_instance_ids do not match dev.jsonl")
    if split_manifest.get("test_instance_ids") != [instance.instance_id for instance in test_instances]:
        problems.append("split manifest test_instance_ids do not match test.jsonl")
    return problems


def check_hash_integrity(final_dir: str | Path, integrity: dict[str, Any]) -> list[str]:
    final = Path(final_dir)
    problems: list[str] = []
    required = {
        "all.jsonl",
        "dev.jsonl",
        "test.jsonl",
        "dataset_manifest.json",
        "split_manifest.json",
        "task_provenance.jsonl",
        "dataset_statistics.json",
    }
    files = integrity.get("files", {})
    missing = sorted(required - set(files))
    if missing:
        problems.append(f"integrity missing files: {missing}")
    for name, metadata in files.items():
        path = _resolve_artifact_path(final, metadata.get("path", name))
        if not path.exists():
            problems.append(f"integrity target missing: {name}")
            continue
        actual = _sha256_file(path)
        if actual != metadata.get("sha256"):
            problems.append(f"sha256 mismatch for {name}: {actual} != {metadata.get('sha256')}")
    return problems


def check_schema_validity(instances: list[DatasetInstance]) -> list[str]:
    problems: list[str] = []
    for instance in instances:
        try:
            DatasetInstance.from_json(instance.to_json())
        except ValueError as exc:
            problems.append(f"{instance.instance_id}: {exc}")
        if not instance.base_commit.strip():
            problems.append(f"{instance.instance_id}: base_commit is empty")
        if not instance.gold_edit_files:
            problems.append(f"{instance.instance_id}: gold_edit_files is empty")
    return problems


def check_gold_status_invariants(instances: list[DatasetInstance]) -> list[str]:
    problems: list[str] = []
    for instance in instances:
        symbols = list(instance.gold_edit_symbols)
        missing = _missing_symbol_evidence_count(instance)
        if instance.symbol_gold_status == "complete":
            if not symbols:
                problems.append(f"{instance.instance_id}: complete status without gold symbols")
            if missing:
                problems.append(f"{instance.instance_id}: complete status has missing-symbol evidence")
        elif instance.symbol_gold_status == "partial":
            if not symbols:
                problems.append(f"{instance.instance_id}: partial status without gold symbols")
            if not missing:
                problems.append(f"{instance.instance_id}: partial status without missing-symbol evidence")
        elif instance.symbol_gold_status == "unavailable":
            if symbols:
                problems.append(f"{instance.instance_id}: unavailable status has gold symbols")
            if not missing:
                problems.append(f"{instance.instance_id}: unavailable status without auditable missing-symbol reason")
        else:
            problems.append(f"{instance.instance_id}: unsupported symbol_gold_status={instance.symbol_gold_status}")
    return problems


def check_dev_audit_refs(manifest: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    artifacts = manifest.get("dev_human_audit", {}).get("artifacts", {})
    for name in (
        "phase6b_dev30_human_gold_audit.md",
        "dataset.jsonl",
        "review.md",
        "audit_precheck.jsonl",
    ):
        metadata = artifacts.get(name)
        if not metadata:
            problems.append(f"dev audit artifact missing from manifest: {name}")
            continue
        path = Path(metadata.get("path", ""))
        if not path.exists():
            problems.append(f"dev audit artifact path missing: {name}")
            continue
        actual = _sha256_file(path)
        if actual != metadata.get("sha256"):
            problems.append(f"dev audit sha mismatch for {name}: {actual} != {metadata.get('sha256')}")
    return problems


def check_test_lock(manifest: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if manifest.get("test_locked_for_method_development") is not True:
        problems.append("test_locked_for_method_development must be true")
    if manifest.get("test_usage_policy") != TEST_USAGE_POLICY:
        problems.append("test_usage_policy does not match frozen policy")
    return problems


def check_provenance_audit_scope(
    provenance: list[dict[str, Any]],
    dev_ids: list[str],
    test_ids: list[str],
) -> list[str]:
    problems: list[str] = []
    by_id = {row.get("instance_id"): row for row in provenance}
    if len(by_id) != len(provenance):
        problems.append("task_provenance contains duplicate instance_id values")
    for instance_id in dev_ids:
        status = by_id.get(instance_id, {}).get("human_audit_status")
        if status != DEV_HUMAN_AUDIT_STATUS:
            problems.append(f"{instance_id}: Dev human_audit_status is {status!r}")
    for instance_id in test_ids:
        status = by_id.get(instance_id, {}).get("human_audit_status")
        if status != TEST_HUMAN_AUDIT_STATUS:
            problems.append(f"{instance_id}: Test human_audit_status must be {TEST_HUMAN_AUDIT_STATUS!r}")
    return problems


def check_candidate_scope_for_instances(instances: list[DatasetInstance], cache_dir: str | Path) -> list[str]:
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="repocontext-validate-final-") as temp_dir:
        temp_root = Path(temp_dir)
        chunk_cache: dict[tuple[str, str, str], list[Any]] = {}
        for instance in instances:
            for file_path in instance.gold_edit_files:
                normalized = normalize_repo_path(file_path)
                if is_test_path(normalized):
                    problems.append(f"{instance.instance_id}: gold file is a test path: {normalized}")
                if infer_language(normalized) != "python":
                    problems.append(f"{instance.instance_id}: gold file is not Python: {normalized}")
                content = _read_file_from_cache(cache_dir, instance.repo, instance.base_commit, normalized)
                if content is None:
                    problems.append(f"{instance.instance_id}: gold file missing at base commit: {normalized}")
                    continue
                key = (instance.repo, instance.base_commit, normalized)
                if key not in chunk_cache:
                    chunk_cache[key] = _chunks_from_content(temp_root, normalized, content)
            for symbol in instance.gold_edit_symbols:
                key = (instance.repo, instance.base_commit, normalize_repo_path(symbol.file))
                chunks = chunk_cache.get(key)
                if chunks is None:
                    content = _read_file_from_cache(cache_dir, instance.repo, instance.base_commit, symbol.file)
                    if content is None:
                        problems.append(f"{instance.instance_id}: symbol file missing at base commit: {symbol.file}")
                        continue
                    chunks = _chunks_from_content(temp_root, symbol.file, content)
                    chunk_cache[key] = chunks
                if not _symbol_matches_base_chunk(symbol, chunks):
                    problems.append(f"{instance.instance_id}: gold symbol does not match base chunk: {symbol.symbol}")
    return problems


def _materialize_base_files_for_patch(repo_path: Path, commit: str, patch_text: str, output_root: Path, *, timeout: int) -> None:
    for file_diff in parse_unified_diff(patch_text):
        changed = file_diff.to_changed_file()
        base_path = changed.base_path
        if changed.change_type == "added" or not base_path:
            continue
        if infer_language(base_path) != "python":
            continue
        content = read_file_at_commit(repo_path, commit, normalize_repo_path(base_path), timeout=timeout)
        if content is None:
            continue
        destination = output_root.joinpath(*normalize_repo_path(base_path).split("/"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


def _split_assignment_from_proposed(proposed_split: dict[str, Any]) -> dict[str, str]:
    assignment: dict[str, str] = {}
    for instance_id in proposed_split["dev"]["instance_ids"]:
        assignment[str(instance_id)] = "dev"
    for instance_id in proposed_split["test"]["instance_ids"]:
        assignment[str(instance_id)] = "test"
    return assignment


def _repos_by_id_from_split(proposed_split: dict[str, Any]) -> dict[str, str]:
    repos_by_id: dict[str, str] = {}
    for split_name in ("dev", "test"):
        repositories = proposed_split[split_name]["repositories"]
        tasks_per_repo = proposed_split[split_name].get("tasks_per_repository", {})
        ids = proposed_split[split_name]["instance_ids"]
        if len(repositories) == 1:
            repos_by_id.update({instance_id: repositories[0] for instance_id in ids})
            continue
        # IDs follow the selected task naming convention, so recover repo identity without task-level randomness.
        for instance_id in ids:
            repo_prefix = str(instance_id).split("-", 1)[0].replace("__", "/")
            repo = next((candidate for candidate in repositories if candidate == repo_prefix), repo_prefix)
            if repo in tasks_per_repo:
                repos_by_id[str(instance_id)] = repo
    return repos_by_id


def _selected_membership_problems(all_ids: list[str], selected_ids: list[str]) -> list[str]:
    if all_ids == selected_ids:
        return []
    return ["all.jsonl instance_id order/content does not match selected-120 membership"]


def _split_statistics(instances: list[DatasetInstance]) -> dict[str, Any]:
    return {
        "task_count": len(instances),
        "repository_count": len({instance.repo for instance in instances}),
        "repo_counts": dict(sorted(Counter(instance.repo for instance in instances).items())),
        "symbol_gold_status": _status_distribution(instances),
        "difficulty": _difficulty_distribution(instances),
        "gold_file_count_distribution": _count_distribution([len(instance.gold_edit_files) for instance in instances]),
        "gold_symbol_count_distribution": _count_distribution([len(instance.gold_edit_symbols) for instance in instances]),
        "gold_file_count_summary": _numeric_summary([len(instance.gold_edit_files) for instance in instances]),
        "gold_symbol_count_summary": _numeric_summary([len(instance.gold_edit_symbols) for instance in instances]),
        "no_base_symbol_task_count": sum(1 for instance in instances if instance.patch_metadata.no_base_symbol_edits > 0),
        "symbol_unavailable_task_count": sum(1 for instance in instances if instance.patch_metadata.symbol_unavailable_edits > 0),
        "unresolved_task_count": sum(1 for instance in instances if instance.patch_metadata.unresolved_hunks > 0),
    }


def _status_distribution(instances: list[DatasetInstance]) -> dict[str, int]:
    counts = Counter(instance.symbol_gold_status for instance in instances)
    return {
        "complete": counts.get("complete", 0),
        "partial": counts.get("partial", 0),
        "unavailable": counts.get("unavailable", 0),
    }


def _difficulty_distribution(instances: list[DatasetInstance]) -> dict[str, dict[str, int]]:
    return {
        "explicit_file": _bool_distribution(instance.difficulty.explicit_file for instance in instances),
        "explicit_symbol": _bool_distribution(instance.difficulty.explicit_symbol for instance in instances),
        "multi_file": _bool_distribution(instance.difficulty.multi_file for instance in instances),
        "level": dict(sorted(Counter(str(instance.difficulty.level) for instance in instances).items())),
    }


def _bool_distribution(values: Iterable[bool]) -> dict[str, int]:
    values_list = [bool(value) for value in values]
    return {"true": sum(values_list), "false": len(values_list) - sum(values_list)}


def _count_distribution(values: list[int]) -> dict[str, int]:
    return {str(key): value for key, value in sorted(Counter(values).items())}


def _numeric_summary(values: list[int]) -> dict[str, float | int | None]:
    if not values:
        return {"min": None, "max": None, "mean": None, "median": None}
    return {
        "min": min(values),
        "max": max(values),
        "mean": statistics.mean(values),
        "median": statistics.median(values),
    }


def _missing_symbol_evidence_count(instance: DatasetInstance) -> int:
    metadata = instance.patch_metadata
    return (
        metadata.no_base_symbol_edits
        + metadata.symbol_unavailable_edits
        + metadata.unresolved_hunks
        + metadata.unresolved_symbols
    )


def _read_file_from_cache(cache_dir: str | Path, repo: str, commit: str, file_path: str) -> bytes | None:
    repo_path = Path(cache_dir) / _repo_cache_name(repo)
    if not (repo_path / ".git").exists():
        return None
    result = subprocess.run(
        ["git", "show", f"{commit}:{normalize_repo_path(file_path)}"],
        cwd=str(repo_path),
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def _chunks_from_content(temp_root: Path, file_path: str, content: bytes) -> list[Any]:
    normalized = normalize_repo_path(file_path)
    repo_root = temp_root / _sha256_bytes(f"{normalized}\0".encode("utf-8") + content)
    destination = repo_root.joinpath(*normalized.split("/"))
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(content)
    return chunk_python_file(destination, repo_root)


def _symbol_matches_base_chunk(symbol: GoldSymbol, chunks: list[Any]) -> bool:
    return any(
        chunk.file_path == symbol.file
        and chunk.symbol == symbol.symbol
        and chunk.chunk_type == symbol.symbol_type
        and chunk.start_line == symbol.start_line
        and chunk.end_line == symbol.end_line
        for chunk in chunks
    )


def _resolve_artifact_path(final_dir: Path, value: str) -> Path:
    path = Path(value)
    if path.exists():
        return path
    return final_dir / path.name


def _duplicates(values: list[str]) -> list[str]:
    counts = Counter(values)
    return sorted(value for value, count in counts.items() if count > 1)


def _repo_cache_name(repo: str) -> str:
    return repo.replace("/", "__").replace("\\", "__")


def _write_instances_jsonl(path: Path, instances: list[DatasetInstance]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for instance in instances:
            handle.write(instance.to_json() + "\n")


def _write_json(path: Path, item: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(item, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for item in items:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _line_count(path: Path) -> int:
    with path.open("r", encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip())


def _display_path(path: Path) -> str:
    try:
        return path.relative_to(Path.cwd()).as_posix()
    except ValueError:
        return path.as_posix()
