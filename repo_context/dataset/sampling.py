from __future__ import annotations

import json
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any, Iterable

from .patch import DiffParseError, parse_unified_diff
from .repository import RepoPreparationResult, ensure_repository_commit, read_file_at_commit
from .schema import DatasetInstance, infer_language, normalize_repo_path
from .swebench import (
    AcceptedTask,
    DifficultyEvidence,
    FilteredTask,
    PilotBuildResult,
    SwebenchAdapterError,
    convert_task_to_dataset_instance,
    detect_difficulty,
    load_rows_from_huggingface,
    load_rows_from_jsonl,
    parse_swebench_row,
    write_pilot_artifacts,
)

DATASET_V1_OUTPUT_DIR = Path("data/dataset_v1")
SELECTION_TARGET = 120
SELECTION_ACCEPTABLE_RANGE = (100, 150)
DEV_TARGET = 30
TEST_TARGET = 90
MAX_TASKS_PER_REPO = 15
MIN_SELECTED_REPOSITORIES = 8


@dataclass(frozen=True)
class EligibilityScanResult:
    source_inventory: dict[str, Any]
    eligibility_records: list[dict[str, Any]]
    accepted: list[AcceptedTask]
    filtered: list[FilteredTask]
    source_fields: list[str] = field(default_factory=list)

    @property
    def candidate_pool(self) -> list[dict[str, Any]]:
        return [candidate_pool_record(accepted, source_index=record["source_index"]) for accepted, record in _accepted_with_records(self)]

    def summary_dict(self) -> dict[str, Any]:
        reasons = Counter(record.get("filter_reason", "") for record in self.eligibility_records if not record["eligible"])
        eligible_repos = sorted({accepted.instance.repo for accepted in self.accepted})
        return {
            "total_rows": self.source_inventory["total_rows"],
            "processed": len(self.eligibility_records),
            "eligible": len(self.accepted),
            "filtered": len(self.filtered),
            "filter_reason_counts": dict(sorted(reasons.items())),
            "eligible_repositories": eligible_repos,
            "eligible_repository_count": len(eligible_repos),
            "source_fields": list(self.source_fields),
            "accounting_invariants": {
                "processed_equals_eligible_plus_filtered": len(self.eligibility_records)
                == len(self.accepted) + len(self.filtered),
                "inventory_total_equals_processed": self.source_inventory["total_rows"] == len(self.eligibility_records),
            },
        }


@dataclass(frozen=True)
class SelectionResult:
    target: int
    acceptable_range: tuple[int, int]
    max_tasks_per_repo: int
    selected: list[dict[str, Any]]
    max_achievable_under_cap: int
    repository_order: list[str]
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blockers

    @property
    def selected_repositories(self) -> list[str]:
        return sorted({item["repo"] for item in self.selected})

    def summary_dict(self) -> dict[str, Any]:
        tasks_per_repo = Counter(item["repo"] for item in self.selected)
        return {
            "target": self.target,
            "acceptable_range": list(self.acceptable_range),
            "selected": len(self.selected),
            "status": "ok" if self.ok else "blocked",
            "blockers": list(self.blockers),
            "warnings": list(self.warnings),
            "max_tasks_per_repository": self.max_tasks_per_repo,
            "max_achievable_under_cap": self.max_achievable_under_cap,
            "repository_order": list(self.repository_order),
            "selected_repositories": self.selected_repositories,
            "selected_repository_count": len(self.selected_repositories),
            "tasks_per_repository": dict(sorted(tasks_per_repo.items())),
            "difficulty_distribution": difficulty_distribution(self.selected),
            "selection_algorithm": selection_algorithm_description(),
            "selected_tasks": list(self.selected),
        }


@dataclass(frozen=True)
class SplitPlan:
    status: str
    dev_repositories: list[str]
    test_repositories: list[str]
    dev_tasks: list[dict[str, Any]]
    test_tasks: list[dict[str, Any]]
    target_dev_tasks: int
    target_test_tasks: int
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blockers

    def to_dict(self) -> dict[str, Any]:
        intersection = sorted(set(self.dev_repositories) & set(self.test_repositories))
        return {
            "status": self.status,
            "freeze_status": "proposed_not_final",
            "policy": split_algorithm_description(),
            "target_dev_tasks": self.target_dev_tasks,
            "target_test_tasks": self.target_test_tasks,
            "dev": {
                "repositories": self.dev_repositories,
                "task_count": len(self.dev_tasks),
                "tasks_per_repository": dict(sorted(Counter(item["repo"] for item in self.dev_tasks).items())),
                "difficulty_distribution": difficulty_distribution(self.dev_tasks),
                "instance_ids": [item["instance_id"] for item in self.dev_tasks],
            },
            "test": {
                "repositories": self.test_repositories,
                "task_count": len(self.test_tasks),
                "tasks_per_repository": dict(sorted(Counter(item["repo"] for item in self.test_tasks).items())),
                "difficulty_distribution": difficulty_distribution(self.test_tasks),
                "instance_ids": [item["instance_id"] for item in self.test_tasks],
            },
            "dev_test_repository_intersection": intersection,
            "blockers": list(self.blockers),
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class Phase6AResult:
    scan: EligibilityScanResult
    selection: SelectionResult
    split: SplitPlan | None
    dev30_result: PilotBuildResult | None

    @property
    def ok(self) -> bool:
        return self.selection.ok and self.split is not None and self.split.ok and self.dev30_result is not None


def load_source_rows(
    *,
    input_jsonl: str | Path | None = None,
    input_parquet: str | Path | None = None,
    dataset_name: str = "princeton-nlp/SWE-bench_Verified",
    split: str = "test",
) -> list[dict[str, Any]]:
    if input_jsonl and input_parquet:
        raise ValueError("Pass only one of input_jsonl or input_parquet")
    if input_jsonl:
        return load_rows_from_jsonl(input_jsonl)
    if input_parquet:
        return load_rows_from_parquet(input_parquet)
    return load_rows_from_huggingface(dataset_name, split)


def load_rows_from_parquet(path: str | Path) -> list[dict[str, Any]]:
    try:
        import pyarrow.parquet as pq  # type: ignore
    except ImportError as exc:
        raise RuntimeError("pyarrow is required to read local SWE-bench parquet files") from exc
    table = pq.read_table(path)
    return [dict(item) for item in table.to_pylist()]


def build_source_inventory(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    total = 0
    for row in rows:
        total += 1
        repo = str(row.get("repo", row.get("repository", ""))).strip() or "<missing>"
        counts[repo] += 1
    return {
        "source": "swe-bench-verified",
        "total_rows": total,
        "unique_repositories": len(counts),
        "repositories": [
            {"repo": repo, "total_source_rows": count}
            for repo, count in sorted(counts.items())
        ],
    }


def scan_eligibility(
    rows: Iterable[dict[str, Any]],
    *,
    cache_dir: str | Path,
    git_timeout: int = 300,
    file_timeout: int = 120,
    progress_every: int | None = None,
    remote_url_overrides: dict[str, str] | None = None,
) -> EligibilityScanResult:
    row_list = list(rows)
    inventory = build_source_inventory(row_list)
    accepted: list[AcceptedTask] = []
    filtered: list[FilteredTask] = []
    records: list[dict[str, Any]] = []
    source_fields: set[str] = set()
    overrides = remote_url_overrides or {}
    repo_level_failures: dict[str, RepoPreparationResult] = {}
    commit_level_failures: dict[tuple[str, str], RepoPreparationResult] = {}

    for source_index, row in enumerate(row_list, start=1):
        if progress_every and (source_index == 1 or source_index % progress_every == 0):
            print(
                f"eligibility progress: {source_index}/{len(row_list)} "
                f"eligible={len(accepted)} filtered={len(filtered)}"
            )
        source_fields.update(row.keys())
        try:
            task = parse_swebench_row(row)
        except SwebenchAdapterError as exc:
            filtered_item = FilteredTask(
                str(row.get("instance_id", row.get("id", ""))),
                str(row.get("repo", row.get("repository", ""))),
                "invalid_row",
                _safe_detail(str(exc)),
                str(row.get("base_commit", row.get("base_sha", row.get("commit", "")))),
            )
            filtered.append(filtered_item)
            records.append(_filtered_record(source_index, filtered_item))
            continue

        if not task.query:
            filtered_item = FilteredTask(task.instance_id, task.repo, "empty_query", base_commit=task.base_commit)
            filtered.append(filtered_item)
            records.append(_filtered_record(source_index, filtered_item))
            continue

        commit_key = (task.repo, task.base_commit)
        repo_failure = repo_level_failures.get(task.repo)
        commit_failure = commit_level_failures.get(commit_key)
        if repo_failure is not None:
            filtered_item = FilteredTask(
                task.instance_id,
                task.repo,
                repo_failure.status,
                _safe_detail(repo_failure.reason),
                task.base_commit,
            )
            filtered.append(filtered_item)
            records.append(_filtered_record(source_index, filtered_item))
            continue
        if commit_failure is not None:
            filtered_item = FilteredTask(
                task.instance_id,
                task.repo,
                commit_failure.status,
                _safe_detail(commit_failure.reason),
                task.base_commit,
            )
            filtered.append(filtered_item)
            records.append(_filtered_record(source_index, filtered_item))
            continue

        repo_result = ensure_repository_commit(
            task.repo,
            task.base_commit,
            cache_dir=cache_dir,
            remote_url=overrides.get(task.repo),
            timeout=git_timeout,
        )
        if not repo_result.ok or repo_result.path is None:
            if repo_result.status in {"clone_failed", "clone_timeout", "fetch_failed", "fetch_timeout"}:
                repo_level_failures[task.repo] = repo_result
            else:
                commit_level_failures[commit_key] = repo_result
            filtered_item = FilteredTask(
                task.instance_id,
                task.repo,
                repo_result.status,
                _safe_detail(repo_result.reason),
                task.base_commit,
            )
            filtered.append(filtered_item)
            records.append(_filtered_record(source_index, filtered_item))
            continue

        try:
            with tempfile.TemporaryDirectory(prefix=f"repocontext-{task.instance_id}-") as temp_dir:
                _materialize_base_files_for_patch(
                    repo_result.path,
                    repo_result.head or task.base_commit,
                    task.patch,
                    Path(temp_dir),
                    timeout=file_timeout,
                )
                instance, extraction = convert_task_to_dataset_instance(task, temp_dir)
                symbol_snippets = _collect_symbol_snippets(instance, Path(temp_dir))
        except (DiffParseError, SwebenchAdapterError, OSError, ValueError) as exc:
            filtered_item = FilteredTask(
                task.instance_id,
                task.repo,
                "conversion_failed",
                _safe_detail(str(exc)),
                task.base_commit,
            )
            filtered.append(filtered_item)
            records.append(_filtered_record(source_index, filtered_item))
            continue

        if not instance.gold_edit_files:
            filtered_item = FilteredTask(
                task.instance_id,
                task.repo,
                "no_base_retrieval_target",
                base_commit=task.base_commit,
            )
            filtered.append(filtered_item)
            records.append(_filtered_record(source_index, filtered_item))
            continue

        _difficulty, difficulty_evidence = detect_difficulty(
            task.problem_statement,
            instance.gold_edit_files,
            instance.gold_edit_symbols,
        )
        accepted_item = AcceptedTask(
            task,
            instance,
            extraction,
            repo_result.path,
            symbol_snippets=symbol_snippets,
            difficulty_evidence=difficulty_evidence,
        )
        accepted.append(accepted_item)
        records.append(_eligible_record(source_index, accepted_item))

    return EligibilityScanResult(inventory, records, accepted, filtered, sorted(source_fields))


def _materialize_base_files_for_patch(
    repo_path: Path,
    commit: str,
    patch_text: str,
    output_root: Path,
    *,
    timeout: int,
) -> None:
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


def deterministic_round_robin_select(
    candidates: list[dict[str, Any]],
    *,
    target: int = SELECTION_TARGET,
    max_tasks_per_repo: int = MAX_TASKS_PER_REPO,
    acceptable_range: tuple[int, int] = SELECTION_ACCEPTABLE_RANGE,
    min_repositories: int = MIN_SELECTED_REPOSITORIES,
) -> SelectionResult:
    groups: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        groups.setdefault(candidate["repo"], []).append(candidate)
    for repo, repo_candidates in groups.items():
        repo_candidates.sort(key=lambda item: item["instance_id"])
        for index, candidate in enumerate(repo_candidates, start=1):
            candidate["repository_rank"] = None
            candidate["within_repo_order"] = index
    repository_order = sorted(groups)
    repo_ranks = {repo: index for index, repo in enumerate(repository_order, start=1)}
    max_achievable = sum(min(len(items), max_tasks_per_repo) for items in groups.values())

    selected: list[dict[str, Any]] = []
    selected_by_repo: Counter[str] = Counter()
    round_index = 1
    while len(selected) < target:
        progressed = False
        for repo in repository_order:
            if len(selected) >= target:
                break
            if selected_by_repo[repo] >= max_tasks_per_repo:
                continue
            repo_candidates = groups[repo]
            within_index = selected_by_repo[repo]
            if within_index >= len(repo_candidates):
                continue
            candidate = dict(repo_candidates[within_index])
            candidate["eligible"] = True
            candidate["repository_rank"] = repo_ranks[repo]
            candidate["within_repo_order"] = within_index + 1
            candidate["round_robin_round"] = round_index
            candidate["selection_index"] = len(selected) + 1
            selected.append(candidate)
            selected_by_repo[repo] += 1
            progressed = True
        if not progressed:
            break
        round_index += 1

    blockers: list[str] = []
    warnings: list[str] = []
    min_acceptable = acceptable_range[0]
    if len(candidates) < min_acceptable:
        blockers.append(
            f"eligible_tasks_below_minimum: eligible={len(candidates)} required_minimum={min_acceptable}"
        )
    if len({item["repo"] for item in selected}) < min_repositories:
        blockers.append(
            f"selected_repositories_below_minimum: selected={len({item['repo'] for item in selected})} "
            f"required={min_repositories}"
        )
    if max_achievable < target:
        message = f"target_not_reachable_under_repo_cap: target={target} max_achievable={max_achievable}"
        if max_achievable < min_acceptable:
            blockers.append(message)
        else:
            warnings.append(message)
    if len(selected) < min_acceptable:
        blockers.append(f"selected_tasks_below_minimum: selected={len(selected)} required_minimum={min_acceptable}")

    return SelectionResult(
        target=target,
        acceptable_range=acceptable_range,
        max_tasks_per_repo=max_tasks_per_repo,
        selected=selected,
        max_achievable_under_cap=max_achievable,
        repository_order=repository_order,
        blockers=blockers,
        warnings=warnings,
    )


def propose_repo_disjoint_split(
    selected: list[dict[str, Any]],
    *,
    dev_target: int = DEV_TARGET,
    test_target: int = TEST_TARGET,
    dev_tolerance: int = 10,
) -> SplitPlan:
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in selected:
        groups.setdefault(item["repo"], []).append(item)
    for repo_items in groups.values():
        repo_items.sort(key=lambda item: item["selection_index"])

    repos = sorted(groups)
    if len(repos) < 2:
        return SplitPlan(
            "blocked",
            repos,
            [],
            [item for repo in repos for item in groups[repo]],
            [],
            dev_target,
            test_target,
            blockers=["cannot_create_repo_disjoint_split_with_fewer_than_two_repositories"],
        )

    selected_features = _feature_values(selected)
    best_key: tuple[Any, ...] | None = None
    best_combo: tuple[str, ...] | None = None
    for size in range(1, len(repos)):
        for combo in combinations(repos, size):
            dev_tasks = [item for repo in combo for item in groups[repo]]
            feature_coverage = len(_feature_values(dev_tasks) & selected_features)
            key = (
                abs(len(dev_tasks) - dev_target),
                -feature_coverage,
                abs((len(selected) - len(dev_tasks)) - test_target),
                len(combo),
                combo,
            )
            if best_key is None or key < best_key:
                best_key = key
                best_combo = combo
    assert best_combo is not None

    dev_repos = list(best_combo)
    test_repos = [repo for repo in repos if repo not in set(dev_repos)]
    dev_tasks = [item for item in selected if item["repo"] in set(dev_repos)]
    test_tasks = [item for item in selected if item["repo"] in set(test_repos)]
    intersection = sorted(set(dev_repos) & set(test_repos))
    blockers: list[str] = []
    warnings: list[str] = []
    if intersection:
        blockers.append(f"dev_test_repository_overlap: {intersection}")
    if abs(len(dev_tasks) - dev_target) > dev_tolerance:
        blockers.append(
            f"dev_target_not_reasonably_approximated: dev={len(dev_tasks)} target={dev_target} tolerance={dev_tolerance}"
        )
    if abs(len(test_tasks) - test_target) > max(dev_tolerance, 20):
        warnings.append(f"test_target_deviation: test={len(test_tasks)} target={test_target}")

    return SplitPlan(
        "proposed" if not blockers else "blocked",
        dev_repos,
        test_repos,
        dev_tasks,
        test_tasks,
        dev_target,
        test_target,
        blockers=blockers,
        warnings=warnings,
    )


def run_phase6a(
    rows: list[dict[str, Any]],
    *,
    output_dir: str | Path = DATASET_V1_OUTPUT_DIR,
    cache_dir: str | Path = "data/cache/repos",
    git_timeout: int = 300,
    file_timeout: int = 120,
    progress_every: int | None = None,
    target: int = SELECTION_TARGET,
    dev_target: int = DEV_TARGET,
    max_tasks_per_repo: int = MAX_TASKS_PER_REPO,
) -> Phase6AResult:
    scan = scan_eligibility(
        rows,
        cache_dir=cache_dir,
        git_timeout=git_timeout,
        file_timeout=file_timeout,
        progress_every=progress_every,
    )
    candidate_pool = scan.candidate_pool
    selection = deterministic_round_robin_select(
        candidate_pool,
        target=target,
        max_tasks_per_repo=max_tasks_per_repo,
    )
    split = propose_repo_disjoint_split(selection.selected, dev_target=dev_target) if selection.ok else None
    dev30_result: PilotBuildResult | None = None
    if split is not None and split.ok:
        selected_ids = {item["instance_id"] for item in split.dev_tasks}
        dev_accepted = [accepted for accepted in scan.accepted if accepted.instance.instance_id in selected_ids]
        dev_accepted.sort(key=lambda item: _selection_index(split.dev_tasks, item.instance.instance_id))
        dev30_result = PilotBuildResult(
            scanned=len(dev_accepted),
            processed=len(dev_accepted),
            accepted=dev_accepted,
            filtered=[],
            source_fields=scan.source_fields,
            skipped_repo_cap=0,
        )
    result = Phase6AResult(scan, selection, split, dev30_result)
    write_phase6a_artifacts(result, output_dir)
    return result


def write_phase6a_artifacts(result: Phase6AResult, output_dir: str | Path) -> dict[str, Path]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    paths = {
        "source_inventory": output / "source_inventory.json",
        "eligibility": output / "eligibility.jsonl",
        "eligibility_summary": output / "eligibility_summary.json",
        "candidate_pool": output / "candidate_pool.jsonl",
        "selection_summary": output / "selection_summary.json",
        "proposed_split": output / "proposed_split.json",
    }
    _write_json(paths["source_inventory"], result.scan.source_inventory)
    _write_jsonl(paths["eligibility"], result.scan.eligibility_records)
    _write_json(paths["eligibility_summary"], result.scan.summary_dict())
    _write_jsonl(paths["candidate_pool"], result.scan.candidate_pool)
    _write_json(paths["selection_summary"], result.selection.summary_dict())
    _write_json(paths["proposed_split"], result.split.to_dict() if result.split is not None else {"status": "blocked"})
    if result.dev30_result is not None:
        write_pilot_artifacts(result.dev30_result, output / "dev30" / "dataset.jsonl")
    return paths


def candidate_pool_record(accepted: AcceptedTask, *, source_index: int) -> dict[str, Any]:
    instance = accepted.instance
    return {
        "eligible": True,
        "source_index": source_index,
        "instance_id": instance.instance_id,
        "repo": instance.repo,
        "base_commit": instance.base_commit,
        "symbol_gold_status": instance.symbol_gold_status,
        "gold_file_count": len(instance.gold_edit_files),
        "gold_symbol_count": len(instance.gold_edit_symbols),
        "difficulty": {
            "explicit_file": instance.difficulty.explicit_file,
            "explicit_symbol": instance.difficulty.explicit_symbol,
            "multi_file": instance.difficulty.multi_file,
            "level": instance.difficulty.level,
        },
    }


def difficulty_distribution(items: list[dict[str, Any]]) -> dict[str, Any]:
    def bool_counts(field_name: str) -> dict[str, int]:
        values = [bool(item.get("difficulty", {}).get(field_name, False)) for item in items]
        return {"true": sum(values), "false": len(values) - sum(values)}

    return {
        "explicit_file": bool_counts("explicit_file"),
        "explicit_symbol": bool_counts("explicit_symbol"),
        "multi_file": bool_counts("multi_file"),
        "symbol_gold_status": dict(sorted(Counter(item.get("symbol_gold_status", "unavailable") for item in items).items())),
    }


def selection_algorithm_description() -> dict[str, Any]:
    return {
        "name": "deterministic_repository_round_robin",
        "steps": [
            "Group eligible candidate tasks by normalized repository name.",
            "Sort repositories by stable repository name.",
            "Sort tasks within each repository by instance_id.",
            "Traverse repositories in round-robin order.",
            "Select at most one next task per repository per round.",
            "Obey max selected tasks per repository.",
            "Stop at target selected count or when no repository can contribute more tasks.",
        ],
        "retrieval_independence": "Uses only source metadata, dataset eligibility, repository identity, and frozen difficulty metadata.",
    }


def split_algorithm_description() -> dict[str, Any]:
    return {
        "name": "deterministic_repo_disjoint_subset_search",
        "status": "proposed_not_final",
        "steps": [
            "Treat repository as the indivisible split unit.",
            "Enumerate deterministic repository subsets for Dev.",
            "Minimize absolute deviation from Dev task target.",
            "Break ties by covering more non-retrieval difficulty metadata values.",
            "Break remaining ties by Test target deviation, repository count, then lexicographic repository tuple.",
            "Assign all non-Dev selected repositories to proposed Test.",
        ],
    }


def _eligible_record(source_index: int, accepted: AcceptedTask) -> dict[str, Any]:
    instance = accepted.instance
    return {
        "source_index": source_index,
        "instance_id": instance.instance_id,
        "repo": instance.repo,
        "base_commit": instance.base_commit,
        "status": "eligible",
        "eligible": True,
        "filter_reason": None,
        "detail": "",
        "symbol_gold_status": instance.symbol_gold_status,
        "gold_file_count": len(instance.gold_edit_files),
        "gold_symbol_count": len(instance.gold_edit_symbols),
    }


def _filtered_record(source_index: int, filtered: FilteredTask) -> dict[str, Any]:
    return {
        "source_index": source_index,
        "instance_id": filtered.instance_id,
        "repo": filtered.repo,
        "base_commit": filtered.base_commit,
        "status": "filtered",
        "eligible": False,
        "filter_reason": filtered.reason,
        "detail": filtered.detail,
    }


def _accepted_with_records(result: EligibilityScanResult) -> list[tuple[AcceptedTask, dict[str, Any]]]:
    records_by_id = {
        record["instance_id"]: record
        for record in result.eligibility_records
        if record["eligible"]
    }
    return [(accepted, records_by_id[accepted.instance.instance_id]) for accepted in result.accepted]


def _collect_symbol_snippets(instance: DatasetInstance, repo_path: Path) -> dict[str, str]:
    snippets: dict[str, str] = {}
    for symbol in instance.gold_edit_symbols:
        source = repo_path.joinpath(*symbol.file.split("/"))
        if not source.exists():
            snippets[_symbol_key(symbol)] = ""
            continue
        file_lines = source.read_text(encoding="utf-8", errors="ignore").splitlines()
        start = max(1, symbol.start_line)
        end = min(symbol.end_line, start + 24, len(file_lines))
        snippets[_symbol_key(symbol)] = "\n".join(
            f"{line_no}: {file_lines[line_no - 1]}" for line_no in range(start, end + 1)
        )
    return snippets


def _symbol_key(symbol: Any) -> str:
    return f"{symbol.file}:{symbol.symbol}:{symbol.symbol_type}:{symbol.start_line}:{symbol.end_line}"


def _feature_values(items: list[dict[str, Any]]) -> set[tuple[str, Any]]:
    values: set[tuple[str, Any]] = set()
    for item in items:
        difficulty = item.get("difficulty", {})
        values.add(("explicit_file", bool(difficulty.get("explicit_file", False))))
        values.add(("explicit_symbol", bool(difficulty.get("explicit_symbol", False))))
        values.add(("multi_file", bool(difficulty.get("multi_file", False))))
        values.add(("symbol_gold_status", item.get("symbol_gold_status", "unavailable")))
    return values


def _selection_index(tasks: list[dict[str, Any]], instance_id: str) -> int:
    for item in tasks:
        if item["instance_id"] == instance_id:
            return int(item["selection_index"])
    return 0


def _write_json(path: Path, item: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(item, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for item in items:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")


def _safe_detail(detail: str, limit: int = 800) -> str:
    cleaned = " ".join(detail.strip().split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3] + "..."
