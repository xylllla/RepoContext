from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from repo_context.chunker import chunk_python_file

from .gold import HunkMappingEvidence, PatchGoldExtraction, extract_edit_gold
from .patch import DiffParseError, parse_unified_diff
from .repository import RepoPreparationResult, prepare_repository
from .schema import SCHEMA_VERSION, DatasetInstance, DifficultyMetadata, GoldSymbol, dedupe_paths, normalize_repo_path


@dataclass(frozen=True)
class SwebenchTask:
    instance_id: str
    repo: str
    base_commit: str
    problem_statement: str
    patch: str
    test_patch: str = ""
    version: str | None = None
    field_names: dict[str, str] = field(default_factory=dict)
    raw_metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def query(self) -> str:
        return normalize_query(self.problem_statement)


@dataclass(frozen=True)
class FilteredTask:
    instance_id: str
    repo: str
    reason: str
    detail: str = ""
    base_commit: str = ""


@dataclass(frozen=True)
class DifficultyEvidence:
    explicit_file: list[str] = field(default_factory=list)
    explicit_symbol: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AcceptedTask:
    task: SwebenchTask
    instance: DatasetInstance
    extraction: PatchGoldExtraction
    repo_path: Path
    symbol_snippets: dict[str, str] = field(default_factory=dict)
    difficulty_evidence: DifficultyEvidence = field(default_factory=DifficultyEvidence)


@dataclass(frozen=True)
class PilotBuildResult:
    scanned: int
    processed: int
    accepted: list[AcceptedTask]
    filtered: list[FilteredTask]
    source_fields: list[str] = field(default_factory=list)
    skipped_repo_cap: int = 0

    @property
    def attempted(self) -> int:
        return self.processed

    def summary_dict(self) -> dict[str, Any]:
        status_counts = Counter(item.instance.symbol_gold_status for item in self.accepted)
        reason_counts = Counter(item.reason for item in self.filtered)
        repos = sorted({item.instance.repo for item in self.accepted})
        tasks_per_repo = Counter(item.instance.repo for item in self.accepted)
        filter_reason_counts = dict(sorted(reason_counts.items()))
        processed_matches = self.processed == len(self.accepted) + len(self.filtered)
        scanned_matches = self.scanned == self.processed + self.skipped_repo_cap
        return {
            "scanned": self.scanned,
            "processed": self.processed,
            "attempted": self.processed,
            "attempted_definition": "deprecated alias for processed",
            "accepted": len(self.accepted),
            "filtered": len(self.filtered),
            "skipped_repo_cap": self.skipped_repo_cap,
            "accounting_invariants": {
                "processed_equals_accepted_plus_filtered": processed_matches,
                "scanned_equals_processed_plus_skipped_repo_cap": scanned_matches,
            },
            "filter_reason_counts": filter_reason_counts,
            "filter_reasons": filter_reason_counts,
            "repositories_represented": repos,
            "tasks_per_repository": dict(sorted(tasks_per_repo.items())),
            "symbol_status": dict(sorted(status_counts.items())),
            "no_base_symbol": sum(item.instance.patch_metadata.no_base_symbol_edits for item in self.accepted),
            "unresolved": sum(item.instance.patch_metadata.unresolved_hunks for item in self.accepted),
            "symbol_unavailable": sum(item.instance.patch_metadata.symbol_unavailable_edits for item in self.accepted),
            "source_fields": list(self.source_fields),
        }


class SwebenchAdapterError(ValueError):
    pass


def normalize_query(problem_statement: str) -> str:
    lines = [line.rstrip() for line in problem_statement.strip().splitlines()]
    return "\n".join(lines).strip()


def parse_swebench_row(row: dict[str, Any]) -> SwebenchTask:
    field_names: dict[str, str] = {}
    instance_id = _get_field(row, ["instance_id", "id"], field_names, "instance_id")
    repo = _get_field(row, ["repo", "repository"], field_names, "repo")
    base_commit = _get_field(row, ["base_commit", "base_sha", "commit"], field_names, "base_commit")
    problem_statement = _get_field(
        row,
        ["problem_statement", "issue", "issue_body", "description"],
        field_names,
        "problem_statement",
    )
    patch = _get_field(row, ["patch", "gold_patch"], field_names, "patch")
    test_patch = _get_optional_field(row, ["test_patch"], field_names, "test_patch")
    version = _get_optional_field(row, ["version"], field_names, "version") or None

    missing = [
        name
        for name, value in {
            "instance_id": instance_id,
            "repo": repo,
            "base_commit": base_commit,
            "problem_statement": problem_statement,
            "patch": patch,
        }.items()
        if not str(value or "").strip()
    ]
    if missing:
        raise SwebenchAdapterError(f"missing required field(s): {', '.join(missing)}")

    return SwebenchTask(
        instance_id=str(instance_id).strip(),
        repo=str(repo).strip(),
        base_commit=str(base_commit).strip(),
        problem_statement=str(problem_statement),
        patch=str(patch),
        test_patch=str(test_patch or ""),
        version=str(version) if version is not None else None,
        field_names=field_names,
        raw_metadata={
            "available_fields": sorted(row.keys()),
            "version": version,
            "test_patch_present": bool(test_patch),
        },
    )


def convert_task_to_dataset_instance(task: SwebenchTask, repo_root: str | Path) -> tuple[DatasetInstance, PatchGoldExtraction]:
    query = task.query
    if not query:
        raise SwebenchAdapterError("empty problem_statement after normalization")
    extraction = extract_edit_gold(repo_root, task.patch)
    difficulty, _evidence = detect_difficulty(task.problem_statement, extraction.gold_edit_files, extraction.gold_edit_symbols)
    instance = DatasetInstance(
        schema_version=SCHEMA_VERSION,
        instance_id=task.instance_id,
        source="swe-bench",
        repo=task.repo,
        base_commit=task.base_commit,
        issue_title=_issue_title(task.problem_statement),
        problem_statement=task.problem_statement,
        query=query,
        gold_edit_files=extraction.gold_edit_files,
        gold_test_files=extraction.gold_test_files,
        changed_files=extraction.changed_files,
        gold_edit_symbols=extraction.gold_edit_symbols,
        symbol_gold_status=extraction.symbol_gold_status,
        difficulty=difficulty,
        patch_metadata=extraction.patch_metadata,
    )
    return instance, extraction


def build_pilot(
    rows: Iterable[dict[str, Any]],
    limit: int,
    cache_dir: str | Path,
    remote_url_overrides: dict[str, str] | None = None,
    git_timeout: int = 300,
    diverse_sampling: bool = False,
    max_tasks_per_repo: int | None = None,
) -> PilotBuildResult:
    accepted: list[AcceptedTask] = []
    filtered: list[FilteredTask] = []
    scanned = 0
    processed = 0
    skipped_repo_cap = 0
    source_fields: set[str] = set()
    overrides = remote_url_overrides or {}
    repo_level_failures: dict[str, RepoPreparationResult] = {}
    commit_level_failures: dict[tuple[str, str], RepoPreparationResult] = {}
    accepted_by_repo: Counter[str] = Counter()
    row_iterable = _repository_round_robin(rows) if diverse_sampling else rows

    for row in row_iterable:
        if len(accepted) >= limit:
            break
        scanned += 1
        source_fields.update(row.keys())
        try:
            task = parse_swebench_row(row)
        except SwebenchAdapterError as exc:
            processed += 1
            filtered.append(
                FilteredTask(
                    str(row.get("instance_id", row.get("id", ""))),
                    str(row.get("repo", row.get("repository", ""))),
                    "invalid_row",
                    _safe_detail(str(exc)),
                    str(row.get("base_commit", row.get("base_sha", row.get("commit", "")))),
                )
            )
            continue
        if max_tasks_per_repo is not None and accepted_by_repo[task.repo] >= max_tasks_per_repo:
            skipped_repo_cap += 1
            continue
        processed += 1
        if not task.query:
            filtered.append(FilteredTask(task.instance_id, task.repo, "empty_query", base_commit=task.base_commit))
            continue

        commit_key = (task.repo, task.base_commit)
        repo_failure = repo_level_failures.get(task.repo)
        commit_failure = commit_level_failures.get(commit_key)
        if repo_failure is not None:
            filtered.append(
                FilteredTask(task.instance_id, task.repo, repo_failure.status, _safe_detail(repo_failure.reason), task.base_commit)
            )
            continue
        if commit_failure is not None:
            filtered.append(
                FilteredTask(task.instance_id, task.repo, commit_failure.status, _safe_detail(commit_failure.reason), task.base_commit)
            )
            continue

        repo_result = prepare_repository(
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
            filtered.append(
                FilteredTask(task.instance_id, task.repo, repo_result.status, _safe_detail(repo_result.reason), task.base_commit)
            )
            continue

        try:
            instance, extraction = convert_task_to_dataset_instance(task, repo_result.path)
        except (DiffParseError, SwebenchAdapterError, OSError, ValueError) as exc:
            filtered.append(FilteredTask(task.instance_id, task.repo, "conversion_failed", _safe_detail(str(exc)), task.base_commit))
            continue

        if not instance.gold_edit_files:
            filtered.append(FilteredTask(task.instance_id, task.repo, "no_base_retrieval_target", base_commit=task.base_commit))
            continue

        _difficulty, difficulty_evidence = detect_difficulty(
            task.problem_statement,
            instance.gold_edit_files,
            instance.gold_edit_symbols,
        )
        accepted.append(
            AcceptedTask(
                task,
                instance,
                extraction,
                repo_result.path,
                symbol_snippets=_collect_symbol_snippets(instance, repo_result.path),
                difficulty_evidence=difficulty_evidence,
            )
        )
        accepted_by_repo[task.repo] += 1

    return PilotBuildResult(scanned, processed, accepted, filtered, sorted(source_fields), skipped_repo_cap)


def load_rows_from_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def load_rows_from_huggingface(dataset_name: str, split: str) -> list[dict[str, Any]]:
    try:
        from datasets import load_dataset  # type: ignore
    except ImportError as exc:
        raise RuntimeError("datasets package is not installed; pass --input-jsonl or install datasets") from exc
    dataset = load_dataset(dataset_name, split=split)
    return [dict(item) for item in dataset]


def detect_difficulty(
    problem_statement: str,
    gold_edit_files: list[str],
    gold_edit_symbols: list[GoldSymbol],
) -> tuple[DifficultyMetadata, DifficultyEvidence]:
    file_matches = _matched_file_evidence(problem_statement, gold_edit_files)
    symbol_matches = _matched_symbol_evidence(problem_statement, gold_edit_symbols)
    difficulty = DifficultyMetadata(
        explicit_file=bool(file_matches),
        explicit_symbol=bool(symbol_matches),
        multi_file=len(dedupe_paths(gold_edit_files)) > 1,
        level=None,
    )
    return difficulty, DifficultyEvidence(explicit_file=file_matches, explicit_symbol=symbol_matches)


def _matched_file_evidence(problem_statement: str, gold_edit_files: list[str]) -> list[str]:
    evidence: list[str] = []
    seen: set[str] = set()
    for path in dedupe_paths(gold_edit_files):
        for candidate in _file_candidates(path):
            match = _find_candidate(problem_statement, candidate, boundary="path")
            if match and match.lower() not in seen:
                seen.add(match.lower())
                evidence.append(match)
                break
    return evidence


def _file_candidates(path: str) -> list[str]:
    normalized = normalize_repo_path(path)
    candidates = [normalized]
    if "/" in normalized:
        candidates.append(normalized.replace("/", "\\"))
    basename = Path(normalized).name
    if basename:
        candidates.append(basename)
    if normalized.endswith(".py"):
        candidates.append(normalized[:-3].replace("/", "."))
    return _dedupe_strings(candidates)


def _matched_symbol_evidence(problem_statement: str, gold_edit_symbols: list[GoldSymbol]) -> list[str]:
    evidence: list[str] = []
    seen: set[str] = set()
    for symbol in gold_edit_symbols:
        for candidate in _symbol_candidates(symbol.symbol):
            boundary = "qualified_symbol" if "." in candidate else "identifier"
            match = _find_candidate(problem_statement, candidate, boundary=boundary)
            if match and match.lower() not in seen:
                seen.add(match.lower())
                evidence.append(match)
                break
    return evidence


def _symbol_candidates(symbol: str) -> list[str]:
    if not symbol:
        return []
    candidates = [symbol]
    if "." in symbol:
        candidates.append(symbol.rsplit(".", 1)[-1])
    return _dedupe_strings(candidates)


def _find_candidate(text: str, candidate: str, boundary: str) -> str | None:
    if not candidate:
        return None
    escaped = re.escape(candidate)
    if boundary == "identifier":
        pattern = rf"(?<![A-Za-z0-9_]){escaped}(?![A-Za-z0-9_])"
    elif boundary == "qualified_symbol":
        pattern = rf"(?<![A-Za-z0-9_.]){escaped}(?![A-Za-z0-9_])"
    else:
        pattern = rf"(?<![A-Za-z0-9_.-]){escaped}(?![A-Za-z0-9_./\\-])"
    match = re.search(pattern, text, flags=re.IGNORECASE)
    return match.group(0) if match else None


def _dedupe_strings(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _repository_round_robin(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        repo = str(row.get("repo", row.get("repository", "")))
        groups.setdefault(repo, []).append(row)
    for repo_rows in groups.values():
        repo_rows.sort(key=lambda item: str(item.get("instance_id", item.get("id", ""))))

    ordered: list[dict[str, Any]] = []
    repo_names = sorted(groups)
    index = 0
    while True:
        added = False
        for repo in repo_names:
            repo_rows = groups[repo]
            if index < len(repo_rows):
                ordered.append(repo_rows[index])
                added = True
        if not added:
            return ordered
        index += 1


def _safe_detail(detail: str, limit: int = 800) -> str:
    cleaned = " ".join(detail.strip().split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3] + "..."


def write_pilot_artifacts(result: PilotBuildResult, output: str | Path) -> dict[str, Path]:
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    review_path = output_path.parent / "review.md"
    checklist_path = output_path.parent / "review_checklist.jsonl"
    summary_path = output_path.parent / "build_summary.json"
    filtered_path = output_path.parent / "filtered.jsonl"

    with output_path.open("w", encoding="utf-8") as handle:
        for accepted in result.accepted:
            handle.write(accepted.instance.to_json() + "\n")

    review_path.write_text(render_review_report(result), encoding="utf-8")

    with checklist_path.open("w", encoding="utf-8") as handle:
        for accepted in result.accepted:
            handle.write(json.dumps(_review_checklist(accepted.instance.instance_id), ensure_ascii=False) + "\n")

    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(result.summary_dict(), handle, ensure_ascii=False, indent=2, sort_keys=True)

    with filtered_path.open("w", encoding="utf-8") as handle:
        for item in result.filtered:
            handle.write(json.dumps(item.__dict__, ensure_ascii=False, sort_keys=True) + "\n")

    return {
        "jsonl": output_path,
        "review": review_path,
        "checklist": checklist_path,
        "summary": summary_path,
        "filtered": filtered_path,
    }


def render_review_report(result: PilotBuildResult) -> str:
    lines: list[str] = ["# RepoContext SWE-bench Pilot Review", ""]
    summary = result.summary_dict()
    lines.extend(
        [
            "## Build Summary",
            "",
            f"- Scanned: {summary['scanned']}",
            f"- Processed: {summary['processed']}",
            f"- Accepted: {summary['accepted']}",
            f"- Filtered: {summary['filtered']}",
            f"- Skipped repo cap: {summary['skipped_repo_cap']}",
            f"- Accounting invariants: {summary['accounting_invariants']}",
            f"- Filter reason counts: {summary['filter_reason_counts']}",
            f"- Repositories represented: {', '.join(summary['repositories_represented'])}",
            f"- Tasks per repository: {summary['tasks_per_repository']}",
            f"- Symbol status: {summary['symbol_status']}",
            f"- no_base_symbol edits: {summary['no_base_symbol']}",
            f"- unresolved hunks: {summary['unresolved']}",
            "",
            "## Manual Acceptance Table",
            "",
            "| Task | Instance | Repo | Query | Edit Files | Edit Symbols | Difficulty | Status | Leakage | Notes |",
            "|---:|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for index, accepted in enumerate(result.accepted, start=1):
        instance = accepted.instance
        lines.append(
            f"| {index} | `{instance.instance_id}` | {instance.repo} | Pending | Pending | Pending | Pending | Pending | Pending |  |"
        )

    for index, accepted in enumerate(result.accepted, start=1):
        instance = accepted.instance
        lines.extend(
            [
                "",
                f"## Task {index}: {instance.instance_id}",
                "",
                "### Metadata",
                "",
                f"- repo: `{instance.repo}`",
                f"- base_commit: `{instance.base_commit}`",
                "",
                "### Query",
                "",
                "```text",
                instance.query,
                "```",
                "",
                "### Difficulty",
                "",
                f"- explicit_file: {instance.difficulty.explicit_file}",
                f"- explicit_file evidence: {_format_evidence(accepted.difficulty_evidence.explicit_file)}",
                f"- explicit_symbol: {instance.difficulty.explicit_symbol}",
                f"- explicit_symbol evidence: {_format_evidence(accepted.difficulty_evidence.explicit_symbol)}",
                f"- multi_file: {instance.difficulty.multi_file}",
                f"- level: {instance.difficulty.level}",
                "",
                "### Patch Summary",
                "",
            ]
        )
        for changed in instance.changed_files:
            lines.append(
                f"- `{changed.display_path}` type={changed.change_type} test={changed.is_test_file} "
                f"available_in_base={changed.available_in_base}"
            )
        lines.extend(["", "### Gold Edit Files", ""])
        for file in instance.gold_edit_files:
            lines.append(f"- `{file}`")
        lines.extend(["", "### Gold Edit Symbols", ""])
        for symbol in instance.gold_edit_symbols:
            lines.append(
                f"- `{symbol.file}` `{symbol.symbol}` {symbol.symbol_type} "
                f"{symbol.start_line}-{symbol.end_line}"
            )
        lines.extend(
            [
                "",
                "### Symbol Gold Status",
                "",
                f"`{instance.symbol_gold_status}`",
                "",
                "### Patch Metadata",
                "",
                f"- new files: {instance.patch_metadata.has_new_files}",
                f"- deleted files: {instance.patch_metadata.has_deleted_files}",
                f"- renames: {instance.patch_metadata.has_renames}",
                f"- no_base_symbol: {instance.patch_metadata.no_base_symbol_edits}",
                f"- symbol_unavailable: {instance.patch_metadata.symbol_unavailable_edits}",
                f"- unresolved: {instance.patch_metadata.unresolved_hunks}",
                "",
                "### Relevant Raw Patch Hunk",
                "",
                "Gold review evidence only; not part of the query.",
                "",
            ]
        )
        lines.extend(_render_patch_evidence(accepted))
        lines.extend(
            [
                "",
                "### Base-Commit Source Snippets",
                "",
            ]
        )
        lines.extend(_render_symbol_snippets(accepted))
        lines.extend(
            [
                "",
                "### Manual Review",
                "",
                "- Query: [ ]",
                "- Base commit: [ ]",
                "- Edit files: [ ]",
                "- Edit symbols: [ ]",
                "- Difficulty metadata: [ ]",
                "- Status: [ ]",
                "- Leakage: [ ]",
                "- Notes:",
            ]
        )
    return "\n".join(lines) + "\n"


def _render_patch_evidence(accepted: AcceptedTask) -> list[str]:
    lines: list[str] = []
    try:
        file_diffs = parse_unified_diff(accepted.task.patch)
    except DiffParseError as exc:
        return [f"- patch parse failed in review rendering: {exc}"]
    for file_diff in file_diffs:
        path = file_diff.base_path or file_diff.display_path
        for hunk in file_diff.hunks:
            evidence = _find_hunk_evidence(accepted.extraction.hunk_evidence, path, hunk.old_start, hunk.old_count, hunk.new_start, hunk.new_count)
            old_lines = evidence.old_touched_lines if evidence is not None else hunk.old_touched_lines()
            if old_lines:
                old_desc = _line_ranges(old_lines)
            else:
                old_desc = f"insertion near old_start={hunk.old_start}, old_count={hunk.old_count}"
            mapped_desc = _mapped_evidence_desc(evidence)
            lines.extend(
                [
                    f"#### `{path}`",
                    "",
                    f"- Patch old touched lines: {old_desc}",
                    f"- Mapped base symbol: {mapped_desc or 'no symbol gold'}",
                    "",
                    "```diff",
                    *_render_hunk_snippet(hunk),
                    "```",
                    "",
                ]
            )
    return lines


def _find_hunk_evidence(
    evidence_items: list[HunkMappingEvidence],
    file_path: str,
    old_start: int,
    old_count: int,
    new_start: int,
    new_count: int,
) -> HunkMappingEvidence | None:
    normalized = normalize_repo_path(file_path)
    for evidence in evidence_items:
        if (
            evidence.file_path == normalized
            and evidence.old_start == old_start
            and evidence.old_count == old_count
            and evidence.new_start == new_start
            and evidence.new_count == new_count
        ):
            return evidence
    return None


def _mapped_evidence_desc(evidence: HunkMappingEvidence | None) -> str:
    if evidence is None:
        return "no extraction evidence"
    parts: list[str] = []
    if evidence.mapped_symbols:
        parts.append(
            ", ".join(
                f"{symbol.symbol} ({symbol.start_line}-{symbol.end_line})" for symbol in evidence.mapped_symbols
            )
        )
    if evidence.no_base_reasons:
        parts.append("no_base_symbol: " + "; ".join(evidence.no_base_reasons))
    if evidence.unresolved_reason:
        parts.append(f"unresolved: {evidence.unresolved_reason}")
    if evidence.symbol_unavailable_edits:
        parts.append("no symbol gold")
    return " | ".join(parts) if parts else "no symbol gold"


def _render_hunk_snippet(hunk: Any, context: int = 4, max_body_lines: int = 40) -> list[str]:
    body = [_format_hunk_line(line) for line in hunk.lines]
    if len(body) <= max_body_lines:
        return [_hunk_header(hunk), *body]

    changed_indexes = [index for index, line in enumerate(hunk.lines) if line.kind in {"add", "delete"}]
    if not changed_indexes:
        return [_hunk_header(hunk), *body[:max_body_lines], "..."]

    windows: list[tuple[int, int]] = []
    for index in changed_indexes:
        start = max(0, index - context)
        end = min(len(body), index + context + 1)
        if windows and start <= windows[-1][1]:
            windows[-1] = (windows[-1][0], max(windows[-1][1], end))
        else:
            windows.append((start, end))

    rendered = [_hunk_header(hunk)]
    for idx, (start, end) in enumerate(windows):
        if idx > 0:
            rendered.append("...")
        rendered.extend(body[start:end])
    return rendered


def _hunk_header(hunk: Any) -> str:
    header = f"@@ -{hunk.old_start},{hunk.old_count} +{hunk.new_start},{hunk.new_count} @@"
    if hunk.section_header:
        header += f" {hunk.section_header}"
    return header


def _format_hunk_line(line: Any) -> str:
    prefixes = {"context": " ", "delete": "-", "add": "+"}
    return f"{prefixes.get(line.kind, ' ')}{line.text}"


def _render_symbol_snippets(accepted: AcceptedTask) -> list[str]:
    lines: list[str] = []
    for symbol in accepted.instance.gold_edit_symbols:
        snippet = accepted.symbol_snippets.get(_symbol_key(symbol), "")
        if not snippet:
            snippet = "Snippet unavailable from accepted base checkout."
        lines.extend(
            [
                f"#### `{symbol.file}` `{symbol.symbol}`",
                "",
                "```text",
                snippet,
                "```",
                "",
            ]
        )
    return lines or ["- No function/method/class gold symbol available."]


def _line_ranges(lines: list[int]) -> str:
    if not lines:
        return ""
    sorted_lines = sorted(set(lines))
    ranges: list[str] = []
    start = prev = sorted_lines[0]
    for line in sorted_lines[1:]:
        if line == prev + 1:
            prev = line
            continue
        ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
        start = prev = line
    ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
    return ", ".join(ranges)


def _format_evidence(values: list[str]) -> str:
    if not values:
        return "none"
    return ", ".join(f"`{value}`" for value in values)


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


def _review_checklist(instance_id: str) -> dict[str, Any]:
    return {
        "instance_id": instance_id,
        "query_ok": None,
        "base_commit_ok": None,
        "edit_files_ok": None,
        "edit_symbols_ok": None,
        "difficulty_ok": None,
        "symbol_status_ok": None,
        "leakage_detected": None,
        "notes": "",
    }


def _issue_title(problem_statement: str) -> str:
    for line in problem_statement.strip().splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:160]
    return ""


def _get_field(row: dict[str, Any], names: list[str], field_names: dict[str, str], logical_name: str) -> Any:
    value = _get_optional_field(row, names, field_names, logical_name)
    return "" if value is None else value


def _get_optional_field(row: dict[str, Any], names: list[str], field_names: dict[str, str], logical_name: str) -> Any:
    for name in names:
        if name in row and row[name] is not None:
            field_names[logical_name] = name
            return row[name]
    return None
