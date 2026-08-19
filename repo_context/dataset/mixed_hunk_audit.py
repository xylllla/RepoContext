from __future__ import annotations

import json
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from repo_context.chunker import chunk_python_file

from .gold import (
    NEW_SYMBOL_DECLARATION_REASON,
    Declaration,
    PatchGoldExtraction,
    _classified_added_declarations,
    _deleted_declarations,
    _insertion_blocks,
    _parse_declaration,
)
from .patch import DiffHunk, parse_unified_diff
from .repository import ensure_repository_commit, read_file_at_commit
from .sampling import load_rows_from_parquet
from .schema import GoldSymbol, infer_language, normalize_repo_path
from .swebench import convert_task_to_dataset_instance, load_rows_from_jsonl, parse_swebench_row

DEFAULT_IMPACT_PATH = Path("data/dataset_v1/mixed_hunk_fix_impact.json")
DEFAULT_BEFORE_SNAPSHOT_PATH = Path("data/dataset_v1/mixed_hunk_fix_before_snapshot.json")
DEFAULT_SELECTION_SUMMARY_PATH = Path("data/dataset_v1/selection_summary.json")
DEFAULT_DEV30_DATASET_PATH = Path("data/dataset_v1/dev30/dataset.jsonl")
DEFAULT_OUTPUT_MD = Path("data/dataset_v1/mixed_hunk_fix_audit.md")
DEFAULT_OUTPUT_JSONL = Path("data/dataset_v1/mixed_hunk_fix_audit.jsonl")
DEFAULT_OUTPUT_SUMMARY = Path("data/dataset_v1/mixed_hunk_fix_audit_summary.json")

HUMAN_DECISION_FIELDS = (
    "new_declaration_correctness",
    "scope_match_correctness",
    "signature_false_positive_check",
    "status_transition_correctness",
    "decision",
    "notes",
)
ALLOWED_HUMAN_DECISIONS = ("ACCEPT_FIX_EFFECT", "FALSE_POSITIVE", "NEEDS_REVIEW", "PIPELINE_BUG")


def build_mixed_hunk_fix_audit(
    *,
    impact_path: str | Path = DEFAULT_IMPACT_PATH,
    before_snapshot_path: str | Path = DEFAULT_BEFORE_SNAPSHOT_PATH,
    source_rows: Iterable[dict[str, Any]],
    cache_dir: str | Path = "data/cache/repos",
    git_timeout: int = 300,
    file_timeout: int = 120,
    selection_summary_path: str | Path = DEFAULT_SELECTION_SUMMARY_PATH,
    dev30_dataset_path: str | Path = DEFAULT_DEV30_DATASET_PATH,
) -> dict[str, Any]:
    impact = _read_json(Path(impact_path))
    before_snapshot = _read_json(Path(before_snapshot_path))
    affected_ids = _no_base_increased_ids(impact)
    rows_by_id = {str(row["instance_id"]): row for row in source_rows}
    selected_ids = set(_selected_ids(Path(selection_summary_path)))
    dev30_ids = set(_dev30_ids(Path(dev30_dataset_path)))

    records: list[dict[str, Any]] = []
    for index, instance_id in enumerate(affected_ids, start=1):
        source_row = rows_by_id.get(instance_id)
        if source_row is None:
            raise ValueError(f"Missing source row for affected task: {instance_id}")
        record = _build_task_audit_record(
            index,
            source_row,
            before_snapshot["tasks"][instance_id],
            selected_120=instance_id in selected_ids,
            dev30=instance_id in dev30_ids,
            cache_dir=cache_dir,
            git_timeout=git_timeout,
            file_timeout=file_timeout,
        )
        records.append(record)

    summary = _summary(records, impact)
    return {
        "rows": records,
        "summary": summary,
        "markdown": render_mixed_hunk_fix_audit(summary, records),
    }


def load_source_rows_for_audit(input_jsonl: str | Path | None = None, input_parquet: str | Path | None = None) -> list[dict[str, Any]]:
    if input_jsonl and input_parquet:
        raise ValueError("Pass only one of input_jsonl or input_parquet")
    if input_jsonl:
        return load_rows_from_jsonl(input_jsonl)
    if input_parquet:
        return load_rows_from_parquet(input_parquet)
    raise ValueError("Provide --input-jsonl or --input-parquet to avoid network-dependent dataset loading")


def write_mixed_hunk_fix_audit(
    audit: dict[str, Any],
    *,
    output_md: str | Path = DEFAULT_OUTPUT_MD,
    output_jsonl: str | Path = DEFAULT_OUTPUT_JSONL,
    output_summary: str | Path = DEFAULT_OUTPUT_SUMMARY,
) -> dict[str, Path]:
    md_path = Path(output_md)
    jsonl_path = Path(output_jsonl)
    summary_path = Path(output_summary)
    for path in (md_path, jsonl_path, summary_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(audit["markdown"], encoding="utf-8")
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for row in audit["rows"]:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    summary_path.write_text(json.dumps(audit["summary"], ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"markdown": md_path, "jsonl": jsonl_path, "summary": summary_path}


def extract_declaration_evidence(
    repo_root: str | Path,
    patch_text: str,
    extraction: PatchGoldExtraction,
) -> list[dict[str, Any]]:
    root = Path(repo_root)
    evidence_items: list[dict[str, Any]] = []
    extraction_by_hunk = {
        _hunk_key(item.file_path, item.old_start, item.old_count, item.new_start, item.new_count): item
        for item in extraction.hunk_evidence
    }
    for file_diff in parse_unified_diff(patch_text):
        changed = file_diff.to_changed_file()
        base_path = changed.base_path
        if not base_path or changed.change_type == "added" or changed.is_test_file or infer_language(base_path) != "python":
            continue
        base_file = root.joinpath(*normalize_repo_path(base_path).split("/"))
        if not base_file.exists():
            continue
        chunks = chunk_python_file(base_file, root)
        base_declarations = _base_declarations(chunks)
        for hunk in file_diff.hunks:
            hunk_evidence = extraction_by_hunk.get(
                _hunk_key(base_path, hunk.old_start, hunk.old_count, hunk.new_start, hunk.new_count)
            )
            if hunk_evidence is None or NEW_SYMBOL_DECLARATION_REASON not in hunk_evidence.no_base_reasons:
                continue
            if not hunk.old_touched_lines():
                continue
            deleted = _deleted_declarations(hunk, chunks)
            added_entries = _added_declaration_entries(hunk, chunks, base_declarations, deleted)
            newly_detected = [entry for entry in added_entries if entry["classified_as_new"]]
            if not newly_detected:
                continue
            evidence_items.append(
                {
                    "file_path": normalize_repo_path(base_path),
                    "hunk_header": _hunk_header(hunk),
                    "hunk": _render_hunk(hunk),
                    "old_touched_lines": hunk.old_touched_lines(),
                    "existing_base_symbols_mapped_from_old_lines": [
                        _symbol_dict(symbol) for symbol in hunk_evidence.mapped_symbols
                    ],
                    "deleted_declarations": [_declaration_dict(item) for item in deleted],
                    "added_declarations": added_entries,
                    "newly_detected_declarations": newly_detected,
                    "reason": NEW_SYMBOL_DECLARATION_REASON,
                }
            )
    return evidence_items


def render_mixed_hunk_fix_audit(summary: dict[str, Any], records: list[dict[str, Any]]) -> str:
    lines: list[str] = [
        "# RepoContext Mixed-Hunk Fix Audit",
        "",
        "This file prepares human audit only. It does not contain retrieval results or automatic human decisions.",
        "",
        "## Summary",
        "",
        f"- affected_task_count: {summary['affected_task_count']}",
        f"- impact_total_affected_task_count: {summary['impact_total_affected_task_count']}",
        f"- impact_no_base_decreased_task_count: {summary['impact_no_base_decreased_task_count']}",
        f"- status_changed_task_count: {summary['status_changed_task_count']}",
        f"- selected_120_affected: {summary['selected_120_affected']}",
        f"- selected_120_status_changed: {summary['selected_120_status_changed']}",
        f"- counts_by_repository: {summary['counts_by_repository']}",
        f"- status_transitions: {summary['status_transitions']}",
        f"- newly_detected_declaration_count_distribution: {summary['newly_detected_declaration_count_distribution']}",
        "",
        "## Human Decision Vocabulary",
        "",
        "- ACCEPT_FIX_EFFECT",
        "- FALSE_POSITIVE",
        "- NEEDS_REVIEW",
        "- PIPELINE_BUG",
        "",
        "## Affected Tasks",
        "",
        "| # | Instance | Repo | selected_120 | dev30 | Impact | no_base before -> after | status before -> after | new declarations |",
        "|---:|---|---|---|---|---|---|---|---:|",
    ]
    for row in records:
        impact = "HIGH IMPACT" if row["status_changed"] else "metadata-only"
        lines.append(
            f"| {row['index']} | `{row['instance_id']}` | {row['repo']} | {row['selected_120']} | {row['dev30']} | "
            f"{impact} | {row['before']['no_base_symbol_edits']} -> {row['after']['no_base_symbol_edits']} | "
            f"{row['before']['symbol_gold_status']} -> {row['after']['symbol_gold_status']} | "
            f"{row['newly_detected_declaration_count']} |"
        )

    for row in records:
        impact = "HIGH IMPACT" if row["status_changed"] else "metadata-only"
        lines.extend(
            [
                "",
                f"## Task {row['index']}: {row['instance_id']}",
                "",
                f"- repo: `{row['repo']}`",
                f"- base_commit: `{row['base_commit']}`",
                f"- selected_120: {row['selected_120']}",
                f"- dev30: {row['dev30']}",
                f"- impact: {impact}",
                f"- no_base_symbol_edits: {row['before']['no_base_symbol_edits']} -> {row['after']['no_base_symbol_edits']}",
                f"- symbol_gold_status: `{row['before']['symbol_gold_status']}` -> `{row['after']['symbol_gold_status']}`",
                "",
                "### Gold Edit Files",
                "",
            ]
        )
        lines.extend(f"- `{path}`" for path in row["gold_edit_files"])
        lines.extend(["", "### Gold Edit Symbols", ""])
        if row["gold_edit_symbols"]:
            lines.extend(
                f"- `{symbol['file']}` `{symbol['symbol']}` {symbol['symbol_type']} {symbol['start_line']}-{symbol['end_line']}"
                for symbol in row["gold_edit_symbols"]
            )
        else:
            lines.append("- none")
        lines.extend(["", "### Newly Detected Declaration Evidence", ""])
        for evidence_index, evidence in enumerate(row["declaration_evidence"], start=1):
            lines.extend(_render_evidence(evidence_index, evidence))
        lines.extend(["", "### Human Decision Fields", ""])
        for field, value in row["human"].items():
            lines.append(f"- {field}: {value}")
    return "\n".join(lines) + "\n"


def _build_task_audit_record(
    index: int,
    source_row: dict[str, Any],
    before_task: dict[str, Any],
    *,
    selected_120: bool,
    dev30: bool,
    cache_dir: str | Path,
    git_timeout: int,
    file_timeout: int,
) -> dict[str, Any]:
    task = parse_swebench_row(source_row)
    repo_result = ensure_repository_commit(task.repo, task.base_commit, cache_dir=cache_dir, timeout=git_timeout)
    if not repo_result.ok or repo_result.path is None or repo_result.head is None:
        raise RuntimeError(f"repository preparation failed for {task.instance_id}: {repo_result.status}: {repo_result.reason}")
    with tempfile.TemporaryDirectory(prefix=f"repocontext-audit-{task.instance_id}-") as temp_dir:
        root = Path(temp_dir)
        _materialize_base_files_for_patch(repo_result.path, repo_result.head, task.patch, root, timeout=file_timeout)
        after_instance, extraction = convert_task_to_dataset_instance(task, root)
        declaration_evidence = extract_declaration_evidence(root, task.patch, extraction)

    before = {
        "no_base_symbol_edits": before_task["patch_metadata"]["no_base_symbol_edits"],
        "symbol_gold_status": before_task["symbol_gold_status"],
    }
    after = {
        "no_base_symbol_edits": after_instance.patch_metadata.no_base_symbol_edits,
        "symbol_gold_status": after_instance.symbol_gold_status,
    }
    return {
        "index": index,
        "instance_id": task.instance_id,
        "repo": task.repo,
        "base_commit": task.base_commit,
        "selected_120": selected_120,
        "dev30": dev30,
        "before": before,
        "after": after,
        "status_changed": before["symbol_gold_status"] != after["symbol_gold_status"],
        "high_impact": before["symbol_gold_status"] == "complete" and after["symbol_gold_status"] == "partial",
        "gold_edit_files": list(after_instance.gold_edit_files),
        "gold_edit_symbols": [_symbol_dict(symbol) for symbol in after_instance.gold_edit_symbols],
        "newly_detected_declaration_count": sum(
            len(item["newly_detected_declarations"]) for item in declaration_evidence
        ),
        "declaration_evidence": declaration_evidence,
        "human": {
            field: "" if field == "notes" else "pending"
            for field in HUMAN_DECISION_FIELDS
        },
    }


def _materialize_base_files_for_patch(repo_path: Path, commit: str, patch_text: str, output_root: Path, *, timeout: int) -> None:
    for file_diff in parse_unified_diff(patch_text):
        changed = file_diff.to_changed_file()
        base_path = changed.base_path
        if not base_path or changed.change_type == "added" or changed.is_test_file:
            continue
        if infer_language(base_path) != "python":
            continue
        content = read_file_at_commit(repo_path, commit, normalize_repo_path(base_path), timeout=timeout)
        if content is None:
            continue
        destination = output_root.joinpath(*normalize_repo_path(base_path).split("/"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


def _added_declaration_entries(
    hunk: DiffHunk,
    chunks: list[Any],
    base_declarations: list[Declaration],
    deleted_declarations: list[Declaration],
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for block in _insertion_blocks(hunk):
        for classified in _classified_added_declarations(block, chunks):
            declaration = classified.declaration
            matching_deleted = [item for item in deleted_declarations if item == declaration]
            base_matches = [item for item in base_declarations if item == declaration]
            scope_declarations = [
                item
                for item in base_declarations
                if item.scope == declaration.scope and item.kind == declaration.kind
            ]
            classified_as_new = classified.role == "formal" and not matching_deleted
            if classified_as_new:
                classification = "new_base_unavailable"
            elif matching_deleted:
                classification = "signature_or_existing_replacement"
            elif classified.role == "local":
                classification = "local_declaration"
            else:
                classification = "non_formal_or_unknown_added_declaration"
            entries.append(
                {
                    **_declaration_dict(declaration),
                    "declaration_role": classified.role,
                    "enclosing_base_symbol": classified.enclosing_base_symbol,
                    "matching_deleted_declarations": [_declaration_dict(item) for item in matching_deleted],
                    "classified_as_new": classified_as_new,
                    "classification": classification,
                    "base_side_same_declaration": "present" if base_matches else "absent",
                    "base_side_same_declaration_matches": [_declaration_dict(item) for item in base_matches],
                    "base_scope_declarations": [_declaration_dict(item) for item in scope_declarations],
                    "reason": NEW_SYMBOL_DECLARATION_REASON if classified_as_new else "",
                }
            )
    return entries


def _base_declarations(chunks: list[Any]) -> list[Declaration]:
    declarations: list[Declaration] = []
    for chunk in chunks:
        if chunk.chunk_type not in {"function", "method", "class"}:
            continue
        first_line = chunk.text.splitlines()[0] if chunk.text.splitlines() else ""
        parsed = _parse_declaration(first_line)
        if parsed is None:
            continue
        kind, name, indent = parsed
        if chunk.chunk_type == "method":
            scope = str(chunk.metadata.get("parent") or chunk.symbol.rsplit(".", 1)[0])
        else:
            scope = "<module>"
        declarations.append(Declaration(kind=kind, name=name, indent=indent, scope=scope))
    return declarations


def _summary(records: list[dict[str, Any]], impact: dict[str, Any]) -> dict[str, Any]:
    repo_counts = Counter(row["repo"] for row in records)
    status_transitions = Counter(
        f"{row['before']['symbol_gold_status']}->{row['after']['symbol_gold_status']}"
        for row in records
    )
    declaration_counts = Counter(str(row["newly_detected_declaration_count"]) for row in records)
    selected_affected = [row["instance_id"] for row in records if row["selected_120"]]
    selected_status_changed = [row["instance_id"] for row in records if row["selected_120"] and row["status_changed"]]
    return {
        "affected_task_count": len(records),
        "expected_affected_task_count": 15,
        "affected_task_count_matches_impact": len(records) == len(_no_base_increased_ids(impact)),
        "impact_total_affected_task_count": impact["affected_task_count"],
        "impact_no_base_changed_task_count": impact["changed_counts"]["patch_metadata.no_base_symbol_edits"],
        "impact_no_base_decreased_task_count": len(_no_base_decreased_ids(impact)),
        "status_changed_task_count": sum(1 for row in records if row["status_changed"]),
        "selected_120_affected": len(selected_affected),
        "selected_120_affected_tasks": selected_affected,
        "selected_120_status_changed": len(selected_status_changed),
        "selected_120_status_changed_tasks": selected_status_changed,
        "counts_by_repository": dict(sorted(repo_counts.items())),
        "status_transitions": dict(sorted(status_transitions.items())),
        "newly_detected_declaration_count_distribution": dict(sorted(declaration_counts.items())),
        "total_newly_detected_declarations": sum(row["newly_detected_declaration_count"] for row in records),
        "high_impact_tasks": [row["instance_id"] for row in records if row["high_impact"]],
        "human_decision_fields": list(HUMAN_DECISION_FIELDS),
        "allowed_human_decisions": list(ALLOWED_HUMAN_DECISIONS),
        "retrieval_used": False,
    }


def _no_base_increased_ids(impact: dict[str, Any]) -> list[str]:
    directional = impact.get("directional_changes", {}).get("patch_metadata.no_base_symbol_edits")
    if directional is not None:
        return list(directional.get("increased", []))
    return list(impact["affected_instance_ids"]["patch_metadata.no_base_symbol_edits"])


def _no_base_decreased_ids(impact: dict[str, Any]) -> list[str]:
    directional = impact.get("directional_changes", {}).get("patch_metadata.no_base_symbol_edits")
    if directional is None:
        return []
    return list(directional.get("decreased", []))


def _render_evidence(index: int, evidence: dict[str, Any]) -> list[str]:
    lines = [
        f"#### Evidence {index}: `{evidence['file_path']}`",
        "",
        f"- hunk_header: `{evidence['hunk_header']}`",
        f"- old_touched_lines: {evidence['old_touched_lines']}",
        f"- reason: {evidence['reason']}",
        "",
        "Mapped existing base symbols:",
        "",
    ]
    mapped = evidence["existing_base_symbols_mapped_from_old_lines"]
    lines.extend(
        f"- `{symbol['symbol']}` {symbol['symbol_type']} {symbol['start_line']}-{symbol['end_line']}"
        for symbol in mapped
    )
    if not mapped:
        lines.append("- none")
    lines.extend(["", "Deleted declarations in hunk:", ""])
    deleted = evidence["deleted_declarations"]
    lines.extend(f"- {_declaration_label(item)}" for item in deleted)
    if not deleted:
        lines.append("- none")
    lines.extend(["", "Added declarations:", ""])
    for declaration in evidence["added_declarations"]:
        marker = "NEW" if declaration["classified_as_new"] else "paired signature/existing replacement"
        lines.append(
            f"- {marker}: {_declaration_label(declaration)}; "
            f"base-side same declaration: {declaration['base_side_same_declaration']}"
        )
        matches = declaration["matching_deleted_declarations"]
        if matches:
            lines.append(f"  matching deleted: {', '.join(_declaration_label(item) for item in matches)}")
        if declaration["classified_as_new"]:
            lines.append(f"  reason: {declaration['reason']}")
    lines.extend(["", "Unified diff hunk:", "", "```diff"])
    lines.extend(evidence["hunk"])
    lines.extend(["```", ""])
    return lines


def _declaration_label(declaration: dict[str, Any]) -> str:
    return (
        f"{declaration['kind']} `{declaration['name']}` "
        f"indent={declaration['indent']} scope=`{declaration['scope']}`"
    )


def _hunk_key(file_path: str, old_start: int, old_count: int, new_start: int, new_count: int) -> tuple[str, int, int, int, int]:
    return (normalize_repo_path(file_path), old_start, old_count, new_start, new_count)


def _hunk_header(hunk: DiffHunk) -> str:
    header = f"@@ -{hunk.old_start},{hunk.old_count} +{hunk.new_start},{hunk.new_count} @@"
    if hunk.section_header:
        header += f" {hunk.section_header}"
    return header


def _render_hunk(hunk: DiffHunk) -> list[str]:
    prefixes = {"context": " ", "delete": "-", "add": "+"}
    return [_hunk_header(hunk), *[f"{prefixes.get(line.kind, ' ')}{line.text}" for line in hunk.lines]]


def _symbol_dict(symbol: GoldSymbol) -> dict[str, Any]:
    return symbol.to_dict()


def _declaration_dict(declaration: Declaration) -> dict[str, Any]:
    return {
        "kind": declaration.kind,
        "name": declaration.name,
        "indent": declaration.indent,
        "scope": declaration.scope,
    }


def _selected_ids(path: Path) -> list[str]:
    if not path.exists():
        return []
    data = _read_json(path)
    return [item["instance_id"] for item in data.get("selected_tasks", [])]


def _dev30_ids(path: Path) -> list[str]:
    if not path.exists():
        return []
    ids: list[str] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                ids.append(json.loads(line)["instance_id"])
    return ids


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
