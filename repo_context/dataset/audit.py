from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from .schema import (
    GOLD_SYMBOL_TYPES,
    DatasetInstance,
    load_dataset_instances_jsonl,
    normalize_repo_path,
    is_test_path,
)
from .swebench import detect_difficulty, normalize_query

DEFAULT_DEV30_DIR = Path("data/dataset_v1/dev30")
DEFAULT_DEV30_DATASET = DEFAULT_DEV30_DIR / "dataset.jsonl"
DEFAULT_DEV30_REVIEW = DEFAULT_DEV30_DIR / "review.md"

EXPECTED_DEV30_REPO_COUNTS = {
    "psf/requests": 8,
    "pydata/xarray": 12,
    "pylint-dev/pylint": 10,
}

HUMAN_FIELDS = (
    "query",
    "base_commit",
    "edit_files",
    "edit_symbols",
    "difficulty",
    "status",
    "leakage",
    "task_suitability",
    "decision",
    "notes",
)
HUMAN_PENDING_VALUE = "pending"
DECISION_VOCABULARY = ("ACCEPT", "TASK_EXCLUDE", "PIPELINE_BUG", "NEEDS_REVIEW")

AUTOMATED_CHECKS = (
    "query_provenance_ok",
    "file_gold_consistency_ok",
    "symbol_status_consistency_ok",
    "difficulty_precheck_ok",
)

EDGE_FLAGS = (
    "partial_symbol_gold",
    "unavailable_symbol_gold",
    "multi_file",
    "no_base_symbol",
    "symbol_unavailable",
    "unresolved",
    "non_python_changed_file",
)

PYLINT_4661_ID = "pylint-dev__pylint-4661"
UNSUPPORTED_SYMBOL_LANGUAGE = "unsupported symbol language"


def build_audit_precheck(
    dataset_path: str | Path = DEFAULT_DEV30_DATASET,
    review_path: str | Path = DEFAULT_DEV30_REVIEW,
) -> dict[str, Any]:
    dataset = Path(dataset_path)
    review = Path(review_path)
    instances = load_dataset_instances_jsonl(dataset)
    review_text = review.read_text(encoding="utf-8")
    rows = build_audit_rows(instances)
    summary = build_audit_summary(
        instances,
        rows,
        dataset_path=dataset,
        review_path=review,
        review_text=review_text,
    )
    return {"rows": rows, "summary": summary}


def write_audit_precheck(
    precheck: dict[str, Any],
    output_dir: str | Path = DEFAULT_DEV30_DIR,
) -> dict[str, Path]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    rows_path = output / "audit_precheck.jsonl"
    summary_path = output / "audit_precheck_summary.json"

    with rows_path.open("w", encoding="utf-8") as handle:
        for row in precheck["rows"]:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    summary_path.write_text(
        json.dumps(precheck["summary"], ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {"audit_precheck": rows_path, "summary": summary_path}


def run_dev30_audit_precheck(
    dataset_path: str | Path = DEFAULT_DEV30_DATASET,
    review_path: str | Path = DEFAULT_DEV30_REVIEW,
    output_dir: str | Path = DEFAULT_DEV30_DIR,
) -> dict[str, Any]:
    precheck = build_audit_precheck(dataset_path, review_path)
    artifacts = write_audit_precheck(precheck, output_dir)
    return {"precheck": precheck, "artifacts": artifacts}


def build_audit_rows(instances: Iterable[DatasetInstance]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, instance in enumerate(instances, start=1):
        rows.append(build_audit_row(instance, input_index=index))
    return rows


def build_audit_row(instance: DatasetInstance, *, input_index: int | None = None) -> dict[str, Any]:
    query_check = _query_provenance_check(instance)
    file_check = _file_gold_consistency_check(instance)
    symbol_check = _symbol_status_consistency_check(instance)
    difficulty_check = _difficulty_precheck(instance)
    edge_flags = _edge_flags(instance)

    automated = {
        "query_provenance_ok": query_check["ok"],
        "file_gold_consistency_ok": file_check["ok"],
        "symbol_status_consistency_ok": symbol_check["ok"],
        "difficulty_precheck_ok": difficulty_check["ok"],
    }
    row: dict[str, Any] = {
        "instance_id": instance.instance_id,
        "repo": instance.repo,
        "symbol_gold_status": instance.symbol_gold_status,
        "automated": automated,
        "edge_flags": edge_flags,
        "human": {field: HUMAN_PENDING_VALUE for field in HUMAN_FIELDS},
        "details": {
            "query_provenance": query_check,
            "file_gold_consistency": file_check,
            "symbol_status_consistency": symbol_check,
            "difficulty_precheck": difficulty_check,
            "high_priority_review": _requires_high_priority_review(instance, edge_flags),
        },
    }
    if input_index is not None:
        row["input_index"] = input_index
    return row


def build_audit_summary(
    instances: list[DatasetInstance],
    rows: list[dict[str, Any]],
    *,
    dataset_path: str | Path,
    review_path: str | Path,
    review_text: str,
) -> dict[str, Any]:
    dataset = Path(dataset_path)
    review = Path(review_path)
    repo_counts = Counter(instance.repo for instance in instances)
    review_task_ids = _review_task_ids(review_text)
    high_priority = [
        row["instance_id"]
        for row in rows
        if row["details"]["high_priority_review"]
    ]
    automated_counts = {
        check: _pass_fail_counts(rows, check)
        for check in AUTOMATED_CHECKS
    }
    automated_failures = {
        check: [
            row["instance_id"]
            for row in rows
            if not row["automated"][check]
        ]
        for check in AUTOMATED_CHECKS
    }

    return {
        "task_count": len(instances),
        "audit_input": {
            "dataset_path": str(dataset),
            "review_path": str(review),
            "dataset_sha256": _sha256_file(dataset),
            "review_sha256": _sha256_file(review),
            "expected_task_count": 30,
            "expected_repository_counts": dict(EXPECTED_DEV30_REPO_COUNTS),
            "repository_counts": dict(sorted(repo_counts.items())),
            "task_count_ok": len(instances) == 30,
            "repository_counts_ok": dict(repo_counts) == EXPECTED_DEV30_REPO_COUNTS,
            "review_task_order_matches_dataset": review_task_ids
            == [instance.instance_id for instance in instances],
        },
        "automated_precheck_counts": automated_counts,
        "automated_precheck_failures": automated_failures,
        "edge_case_counts": _edge_case_counts(instances, rows),
        "high_priority_review_task_count": len(high_priority),
        "high_priority_review_tasks": high_priority,
        "human_fields": list(HUMAN_FIELDS),
        "human_initial_value": HUMAN_PENDING_VALUE,
        "decision_vocabulary": list(DECISION_VOCABULARY),
        "pylint_4661_check": _pylint_4661_check(instances, rows, review_text),
    }


def _query_provenance_check(instance: DatasetInstance) -> dict[str, Any]:
    expected = normalize_query(instance.problem_statement)
    metadata_ok = _metadata_consistency_ok(instance)
    return {
        "ok": instance.query == expected and metadata_ok,
        "query_matches_frozen_normalizer": instance.query == expected,
        "base_commit_present": bool(instance.base_commit.strip()),
        "repo_instance_prefix_ok": instance.instance_id.startswith(f"{instance.repo.replace('/', '__')}-"),
        "repo_present": bool(instance.repo.strip()),
        "source": "normalize_query(problem_statement)",
        "leakage_proxy": "query equality to frozen problem_statement normalization",
    }


def _metadata_consistency_ok(instance: DatasetInstance) -> bool:
    return (
        bool(instance.base_commit.strip())
        and bool(instance.repo.strip())
        and instance.instance_id.startswith(f"{instance.repo.replace('/', '__')}-")
    )


def _file_gold_consistency_check(instance: DatasetInstance) -> dict[str, Any]:
    problems: list[str] = []
    checked_files: list[dict[str, Any]] = []
    if not instance.gold_edit_files:
        problems.append("gold_edit_files is empty")

    for file_path in instance.gold_edit_files:
        normalized = normalize_repo_path(file_path)
        matching = _matching_changed_files(instance, normalized)
        file_ok = True
        file_problems: list[str] = []
        if file_path != normalized:
            file_ok = False
            file_problems.append("path is not normalized")
        if is_test_path(normalized):
            file_ok = False
            file_problems.append("gold edit file is a test path")
        if not matching:
            file_ok = False
            file_problems.append("gold edit file is not present in changed_files")
        elif not any(_is_retrievable_impl_changed_file(changed) for changed in matching):
            file_ok = False
            file_problems.append("gold edit file is not an available base-side Python implementation target")
        problems.extend(f"{normalized}: {problem}" for problem in file_problems)
        checked_files.append(
            {
                "file": normalized,
                "ok": file_ok,
                "matching_changed_files": [
                    _changed_file_path(changed)
                    for changed in matching
                ],
                "problems": file_problems,
            }
        )

    non_python_changed_files = [
        _changed_file_path(changed)
        for changed in instance.changed_files
        if changed.language != "python"
    ]
    return {
        "ok": not problems,
        "problems": problems,
        "checked_files": checked_files,
        "non_python_changed_files": non_python_changed_files,
    }


def _matching_changed_files(instance: DatasetInstance, file_path: str) -> list[Any]:
    return [
        changed
        for changed in instance.changed_files
        if file_path in {changed.base_path, changed.display_path}
    ]


def _is_retrievable_impl_changed_file(changed: Any) -> bool:
    return bool(changed.available_in_base) and not bool(changed.is_test_file) and changed.language == "python"


def _changed_file_path(changed: Any) -> str:
    return changed.display_path or changed.base_path


def _symbol_status_consistency_check(instance: DatasetInstance) -> dict[str, Any]:
    symbols = list(instance.gold_edit_symbols)
    invalid_symbol_types = [
        symbol.symbol_type
        for symbol in symbols
        if symbol.symbol_type not in GOLD_SYMBOL_TYPES
    ]
    patch_metadata = instance.patch_metadata
    missing_indicators = {
        "no_base_symbol_edits": patch_metadata.no_base_symbol_edits,
        "symbol_unavailable_edits": patch_metadata.symbol_unavailable_edits,
        "unresolved_hunks": patch_metadata.unresolved_hunks,
        "unresolved_symbols": patch_metadata.unresolved_symbols,
    }
    has_missing_symbol_work = any(value > 0 for value in missing_indicators.values())
    unsupported_language_unresolved = sum(
        1 for reason in patch_metadata.unresolved_reasons if reason == UNSUPPORTED_SYMBOL_LANGUAGE
    )
    possible_python_mapping_unresolved = max(
        patch_metadata.unresolved_hunks - unsupported_language_unresolved,
        0,
    )

    if instance.symbol_gold_status == "complete":
        ok = bool(symbols) and not has_missing_symbol_work and not invalid_symbol_types
        expected_shape = "symbols present and no missing symbol indicators"
    elif instance.symbol_gold_status == "partial":
        ok = bool(symbols) and has_missing_symbol_work and not invalid_symbol_types
        expected_shape = "symbols present plus unavailable/no-base/unresolved edit evidence"
    else:
        ok = not symbols and has_missing_symbol_work and not invalid_symbol_types
        expected_shape = "no symbols asserted and missing-symbol reason is auditable"

    return {
        "ok": ok,
        "expected_shape": expected_shape,
        "gold_symbol_count": len(symbols),
        "invalid_symbol_types": invalid_symbol_types,
        "missing_indicators": missing_indicators,
        "unsupported_symbol_language_unresolved": unsupported_language_unresolved,
        "possible_python_mapping_unresolved": possible_python_mapping_unresolved,
    }


def _difficulty_precheck(instance: DatasetInstance) -> dict[str, Any]:
    expected, evidence = detect_difficulty(
        instance.problem_statement,
        list(instance.gold_edit_files),
        list(instance.gold_edit_symbols),
    )
    actual = instance.difficulty
    ok = (
        actual.explicit_file == expected.explicit_file
        and actual.explicit_symbol == expected.explicit_symbol
        and actual.multi_file == expected.multi_file
        and actual.level is None
    )
    return {
        "ok": ok,
        "expected": expected.to_dict(),
        "actual": actual.to_dict(),
        "explicit_file_evidence": list(evidence.explicit_file),
        "explicit_symbol_evidence": list(evidence.explicit_symbol),
    }


def _edge_flags(instance: DatasetInstance) -> dict[str, bool]:
    patch_metadata = instance.patch_metadata
    return {
        "partial_symbol_gold": instance.symbol_gold_status == "partial",
        "unavailable_symbol_gold": instance.symbol_gold_status == "unavailable",
        "multi_file": instance.difficulty.multi_file,
        "no_base_symbol": patch_metadata.no_base_symbol_edits > 0,
        "symbol_unavailable": patch_metadata.symbol_unavailable_edits > 0,
        "unresolved": patch_metadata.unresolved_hunks > 0,
        "non_python_changed_file": any(changed.language != "python" for changed in instance.changed_files),
    }


def _requires_high_priority_review(instance: DatasetInstance, edge_flags: dict[str, bool]) -> bool:
    return instance.symbol_gold_status != "complete" or any(edge_flags.values())


def _edge_case_counts(instances: list[DatasetInstance], rows: list[dict[str, Any]]) -> dict[str, int]:
    status_counts = Counter(instance.symbol_gold_status for instance in instances)
    counts = {
        "complete": status_counts.get("complete", 0),
        "partial": status_counts.get("partial", 0),
        "unavailable": status_counts.get("unavailable", 0),
    }
    for flag in EDGE_FLAGS:
        counts[flag] = sum(1 for row in rows if row["edge_flags"][flag])
    return counts


def _pylint_4661_check(
    instances: list[DatasetInstance],
    rows: list[dict[str, Any]],
    review_text: str,
) -> dict[str, Any]:
    instance = next((item for item in instances if item.instance_id == PYLINT_4661_ID), None)
    row = next((item for item in rows if item["instance_id"] == PYLINT_4661_ID), None)
    if instance is None or row is None:
        return {"present": False, "ok": False}

    setup_cfg_changed = any(_changed_file_path(changed) == "setup.cfg" for changed in instance.changed_files)
    unsupported_count = row["details"]["symbol_status_consistency"]["unsupported_symbol_language_unresolved"]
    python_mapping_count = row["details"]["symbol_status_consistency"]["possible_python_mapping_unresolved"]
    section = _review_section(review_text, PYLINT_4661_ID)
    review_setup_hunks = section.count("#### `setup.cfg`")
    review_setup_unresolved = section.count("Mapped base symbol: unresolved: unsupported symbol language")
    expected_reasons = [UNSUPPORTED_SYMBOL_LANGUAGE] * 3
    facts = {
        "present": True,
        "python_gold_file_ok": instance.gold_edit_files == ["pylint/config/__init__.py"],
        "setup_cfg_changed_ok": setup_cfg_changed,
        "symbol_gold_status_ok": instance.symbol_gold_status == "unavailable",
        "gold_edit_symbols_empty_ok": not instance.gold_edit_symbols,
        "unresolved_hunks_ok": instance.patch_metadata.unresolved_hunks == 3,
        "unresolved_reasons_ok": instance.patch_metadata.unresolved_reasons == expected_reasons,
        "review_setup_cfg_hunk_count": review_setup_hunks,
        "review_setup_cfg_unresolved_count": review_setup_unresolved,
        "review_setup_cfg_unresolved_ok": review_setup_hunks == 3 and review_setup_unresolved == 3,
        "unsupported_symbol_language_unresolved": unsupported_count,
        "possible_python_mapping_unresolved": python_mapping_count,
        "not_python_ast_mapping_failure": unsupported_count == 3 and python_mapping_count == 0,
    }
    facts["ok"] = all(value is True for key, value in facts.items() if key.endswith("_ok")) and facts[
        "not_python_ast_mapping_failure"
    ]
    return facts


def _pass_fail_counts(rows: list[dict[str, Any]], check: str) -> dict[str, int]:
    passed = sum(1 for row in rows if row["automated"][check])
    return {"pass": passed, "fail": len(rows) - passed}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _review_task_ids(review_text: str) -> list[str]:
    return re.findall(r"^## Task \d+: ([^\s]+)$", review_text, flags=re.MULTILINE)


def _review_section(review_text: str, instance_id: str) -> str:
    match = re.search(rf"^## Task \d+: {re.escape(instance_id)}\s*$", review_text, flags=re.MULTILINE)
    if not match:
        return ""
    next_match = re.search(r"^## Task \d+: ", review_text[match.end() :], flags=re.MULTILINE)
    if next_match is None:
        return review_text[match.start() :]
    return review_text[match.start() : match.end() + next_match.start()]
