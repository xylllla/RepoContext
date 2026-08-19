from __future__ import annotations

import json
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from repo_context.chunker import chunk_python_file
from repo_context.schema import CodeChunk

from .gold import (
    DECLARATION_ROLE_FORMAL,
    DECLARATION_ROLE_LOCAL,
    NEW_SYMBOL_DECLARATION_REASON,
    PatchGoldExtraction,
    _chunk_header_indent,
    _classified_added_declarations,
    _insertion_blocks,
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
DEFAULT_OUTPUT_MD = Path("data/dataset_v1/local_declaration_decrease_audit.md")
DEFAULT_OUTPUT_JSONL = Path("data/dataset_v1/local_declaration_decrease_audit.jsonl")
DEFAULT_OUTPUT_SUMMARY = Path("data/dataset_v1/local_declaration_decrease_audit_summary.json")

HUMAN_DECISION_FIELDS = (
    "local_declaration_correctness",
    "enclosing_owner_correctness",
    "formal_symbol_suppression_check",
    "status_transition_correctness",
    "decision",
    "notes",
)
ALLOWED_HUMAN_DECISIONS = (
    "ACCEPT_DECREASE",
    "FALSE_NEGATIVE_FORMAL_SYMBOL",
    "NEEDS_REVIEW",
    "PIPELINE_BUG",
)


def load_source_rows_for_decrease_audit(
    input_jsonl: str | Path | None = None,
    input_parquet: str | Path | None = None,
) -> list[dict[str, Any]]:
    if input_jsonl and input_parquet:
        raise ValueError("Pass only one of input_jsonl or input_parquet")
    if input_jsonl:
        return load_rows_from_jsonl(input_jsonl)
    if input_parquet:
        return load_rows_from_parquet(input_parquet)
    raise ValueError("Provide --input-jsonl or --input-parquet to avoid network-dependent dataset loading")


def build_local_declaration_decrease_audit(
    *,
    source_rows: Iterable[dict[str, Any]],
    impact_path: str | Path = DEFAULT_IMPACT_PATH,
    before_snapshot_path: str | Path = DEFAULT_BEFORE_SNAPSHOT_PATH,
    cache_dir: str | Path = "data/cache/repos",
    git_timeout: int = 300,
    file_timeout: int = 120,
    selection_summary_path: str | Path = DEFAULT_SELECTION_SUMMARY_PATH,
    dev30_dataset_path: str | Path = DEFAULT_DEV30_DATASET_PATH,
    expected_decrease_count: int | None = 7,
) -> dict[str, Any]:
    impact = _read_json(Path(impact_path))
    before_snapshot = _read_json(Path(before_snapshot_path))
    decreased_ids = _decreased_no_base_ids(impact)
    if expected_decrease_count is not None and len(decreased_ids) != expected_decrease_count:
        raise ValueError(f"Expected {expected_decrease_count} decreased tasks, got {len(decreased_ids)}")

    rows_by_id = {str(row["instance_id"]): row for row in source_rows}
    selected_ids = set(_selected_ids(Path(selection_summary_path)))
    dev30_ids = set(_dev30_ids(Path(dev30_dataset_path)))

    records: list[dict[str, Any]] = []
    for index, instance_id in enumerate(decreased_ids, start=1):
        source_row = rows_by_id.get(instance_id)
        if source_row is None:
            raise ValueError(f"Missing source row for decreased task: {instance_id}")
        before_task = before_snapshot["tasks"][instance_id]
        records.append(
            _build_decrease_record(
                index,
                source_row,
                before_task,
                selected_120=instance_id in selected_ids,
                dev30=instance_id in dev30_ids,
                cache_dir=cache_dir,
                git_timeout=git_timeout,
                file_timeout=file_timeout,
            )
        )

    summary = _summary(records, impact)
    return {
        "rows": records,
        "summary": summary,
        "markdown": render_local_declaration_decrease_audit(summary, records),
    }


def write_local_declaration_decrease_audit(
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
    summary_path.write_text(
        json.dumps(audit["summary"], ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {"markdown": md_path, "jsonl": jsonl_path, "summary": summary_path}


def render_local_declaration_decrease_audit(summary: dict[str, Any], records: list[dict[str, Any]]) -> str:
    lines: list[str] = [
        "# RepoContext Local Declaration Decrease Audit",
        "",
        "This file prepares human audit only. It does not contain retrieval results or automatic human decisions.",
        "",
        "## Summary",
        "",
        f"- decreased_task_count: {summary['decreased_task_count']}",
        f"- selected_120_count: {summary['selected_120_count']}",
        f"- selected_120_tasks: {summary['selected_120_tasks']}",
        f"- dev30_count: {summary['dev30_count']}",
        f"- dev30_tasks: {summary['dev30_tasks']}",
        f"- status_changed_task_count: {summary['status_changed_task_count']}",
        f"- counts_by_repository: {summary['counts_by_repository']}",
        f"- insertion_type_counts: {summary['insertion_type_counts']}",
        f"- declaration_role_counts: {summary['declaration_role_counts']}",
        "",
        "## Human Decision Vocabulary",
        "",
        *[f"- {decision}" for decision in ALLOWED_HUMAN_DECISIONS],
        "",
        "## Decreased Tasks",
        "",
        "| # | Instance | Repo | selected_120 | dev30 | no_base before -> after | status before -> after | declarations |",
        "|---:|---|---|---|---|---|---|---:|",
    ]
    for row in records:
        lines.append(
            f"| {row['index']} | `{row['instance_id']}` | {row['repo']} | {row['selected_120']} | "
            f"{row['dev30']} | {row['before']['no_base_symbol_edits']} -> {row['after']['no_base_symbol_edits']} | "
            f"{row['before']['symbol_gold_status']} -> {row['after']['symbol_gold_status']} | "
            f"{row['removed_declaration_evidence_count']} |"
        )

    for row in records:
        lines.extend(
            [
                "",
                f"## Task {row['index']}: {row['instance_id']}",
                "",
                f"- repo: `{row['repo']}`",
                f"- base_commit: `{row['base_commit']}`",
                f"- selected_120: {row['selected_120']}",
                f"- dev30: {row['dev30']}",
                f"- no_base_symbol_edits: {row['before']['no_base_symbol_edits']} -> {row['after']['no_base_symbol_edits']}",
                f"- symbol_gold_status: `{row['before']['symbol_gold_status']}` -> `{row['after']['symbol_gold_status']}`",
                f"- status_transition_reason: {row['status_transition_reason']}",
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
        lines.extend(["", "### Removed No-Base Declaration Evidence", ""])
        for evidence_index, evidence in enumerate(row["declaration_evidence"], start=1):
            lines.extend(_render_evidence(evidence_index, evidence))
        if not row["declaration_evidence"]:
            lines.append("- No declaration evidence found; requires human review.")
        lines.extend(["", "### Human Decision Fields", ""])
        for field, value in row["human"].items():
            lines.append(f"- {field}: {value}")
    return "\n".join(lines) + "\n"


def _build_decrease_record(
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

    with tempfile.TemporaryDirectory(prefix=f"repocontext-decrease-{task.instance_id}-") as temp_dir:
        root = Path(temp_dir)
        _materialize_base_files_for_patch(repo_result.path, repo_result.head, task.patch, root, timeout=file_timeout)
        after_instance, extraction = convert_task_to_dataset_instance(task, root)
        evidence = extract_removed_no_base_declaration_evidence(root, task.patch, extraction)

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
        "status_transition_reason": _status_transition_reason(before, after, after_instance.gold_edit_symbols),
        "gold_edit_files": list(after_instance.gold_edit_files),
        "gold_edit_symbols": [_symbol_dict(symbol) for symbol in after_instance.gold_edit_symbols],
        "removed_no_base_count": before["no_base_symbol_edits"] - after["no_base_symbol_edits"],
        "removed_declaration_evidence_count": len(evidence),
        "declaration_evidence": evidence,
        "human": {field: "" if field == "notes" else "pending" for field in HUMAN_DECISION_FIELDS},
    }


def extract_removed_no_base_declaration_evidence(
    repo_root: str | Path,
    patch_text: str,
    extraction: PatchGoldExtraction,
) -> list[dict[str, Any]]:
    root = Path(repo_root)
    evidence_items: list[dict[str, Any]] = []
    current_evidence_by_hunk = {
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
        for hunk in file_diff.hunks:
            hunk_evidence = current_evidence_by_hunk.get(
                _hunk_key(base_path, hunk.old_start, hunk.old_count, hunk.new_start, hunk.new_count)
            )
            for block in _insertion_blocks(hunk):
                declarations = []
                for classified in _classified_added_declarations(block, chunks):
                    if classified.role == DECLARATION_ROLE_FORMAL:
                        continue
                    owner = _owner_for_classified_declaration(classified.enclosing_base_symbol, chunks, block)
                    declarations.append(
                        {
                            "kind": classified.declaration.kind,
                            "name": classified.declaration.name,
                            "indent": classified.declaration.indent,
                            "scope": classified.declaration.scope,
                            "classification_after_fix2": _classification_label(classified.role),
                            "declaration_role": classified.role,
                            "previous_no_base_reason": NEW_SYMBOL_DECLARATION_REASON,
                            "why_no_base_is_now_removed": _why_removed(classified.role, owner, block),
                            "base_side_anchors": _base_side_anchors(block, owner),
                            "base_enclosing_formal_symbol": _owner_dict(owner),
                            "requires_human_review": classified.role != DECLARATION_ROLE_LOCAL or owner is None,
                        }
                    )
                if declarations:
                    evidence_items.append(
                        {
                            "file_path": normalize_repo_path(base_path),
                            "hunk_header": _hunk_header(hunk),
                            "hunk": _render_hunk(hunk),
                            "insertion_type": _insertion_type(hunk, block, declarations),
                            "current_mapped_symbols": [
                                _symbol_dict(symbol) for symbol in (hunk_evidence.mapped_symbols if hunk_evidence else [])
                            ],
                            "current_no_base_reasons": list(hunk_evidence.no_base_reasons if hunk_evidence else []),
                            "added_declarations": declarations,
                        }
                    )
    return evidence_items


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


def _summary(records: list[dict[str, Any]], impact: dict[str, Any]) -> dict[str, Any]:
    selected_tasks = [row["instance_id"] for row in records if row["selected_120"]]
    dev30_tasks = [row["instance_id"] for row in records if row["dev30"]]
    status_changed_tasks = [row["instance_id"] for row in records if row["status_changed"]]
    insertion_types = Counter(
        evidence["insertion_type"]
        for row in records
        for evidence in row["declaration_evidence"]
    )
    declaration_roles = Counter(
        declaration["declaration_role"]
        for row in records
        for evidence in row["declaration_evidence"]
        for declaration in evidence["added_declarations"]
    )
    return {
        "decreased_task_count": len(records),
        "expected_decreased_task_count": 7,
        "decreased_task_count_matches_impact": len(records) == len(_decreased_no_base_ids(impact)),
        "impact_no_base_decreased_task_count": len(_decreased_no_base_ids(impact)),
        "counts_by_repository": dict(sorted(Counter(row["repo"] for row in records).items())),
        "selected_120_count": len(selected_tasks),
        "selected_120_tasks": selected_tasks,
        "dev30_count": len(dev30_tasks),
        "dev30_tasks": dev30_tasks,
        "status_changed_task_count": len(status_changed_tasks),
        "status_changed_tasks": status_changed_tasks,
        "status_transitions": dict(
            sorted(
                Counter(
                    f"{row['before']['symbol_gold_status']}->{row['after']['symbol_gold_status']}"
                    for row in records
                ).items()
            )
        ),
        "insertion_type_counts": dict(sorted(insertion_types.items())),
        "declaration_role_counts": dict(sorted(declaration_roles.items())),
        "records_requiring_human_review": [
            row["instance_id"]
            for row in records
            if any(
                declaration["requires_human_review"]
                for evidence in row["declaration_evidence"]
                for declaration in evidence["added_declarations"]
            )
        ],
        "human_decision_fields": list(HUMAN_DECISION_FIELDS),
        "allowed_human_decisions": list(ALLOWED_HUMAN_DECISIONS),
        "retrieval_used": False,
    }


def _decreased_no_base_ids(impact: dict[str, Any]) -> list[str]:
    try:
        return list(impact["directional_changes"]["patch_metadata.no_base_symbol_edits"]["decreased"])
    except KeyError as exc:
        raise ValueError("Impact artifact does not contain directional no_base decrease data") from exc


def _owner_for_classified_declaration(symbol: str | None, chunks: list[CodeChunk], block: Any) -> CodeChunk | None:
    if not symbol:
        return None
    candidates = [
        chunk
        for chunk in chunks
        if chunk.symbol == symbol and chunk.chunk_type in {"function", "method"}
    ]
    if not candidates:
        return None
    boundary = block.boundary
    if boundary is not None:
        containing_boundary = [
            chunk for chunk in candidates if chunk.start_line < boundary < chunk.end_line
        ]
        if containing_boundary:
            return _smallest_chunk(containing_boundary)

    anchor_lines = [line for line in (block.previous_old_line, block.next_old_line) if line is not None]
    containing_anchor = [
        chunk
        for chunk in candidates
        if any(chunk.start_line <= line <= chunk.end_line for line in anchor_lines)
    ]
    if containing_anchor:
        return _smallest_chunk(containing_anchor)

    tail_owner = [
        chunk for chunk in candidates if block.previous_old_line is not None and block.previous_old_line == chunk.end_line
    ]
    if tail_owner:
        return _smallest_chunk(tail_owner)
    return None


def _smallest_chunk(chunks: list[CodeChunk]) -> CodeChunk:
    return min(chunks, key=lambda chunk: (chunk.end_line - chunk.start_line, chunk.start_line))


def _base_side_anchors(block: Any, owner: CodeChunk | None) -> dict[str, Any]:
    boundary = block.boundary
    data: dict[str, Any] = {
        "previous_old_line": block.previous_old_line,
        "next_old_line": block.next_old_line,
        "boundary": boundary,
    }
    if owner is None:
        data.update(
            {
                "previous_anchor_inside_owner": None,
                "next_anchor_inside_owner": None,
                "boundary_inside_owner": None,
                "previous_anchor_is_owner_end": None,
            }
        )
        return data
    data.update(
        {
            "previous_anchor_inside_owner": _line_inside_owner(block.previous_old_line, owner),
            "next_anchor_inside_owner": _line_inside_owner(block.next_old_line, owner),
            "boundary_inside_owner": None if boundary is None else owner.start_line < boundary < owner.end_line,
            "previous_anchor_is_owner_end": block.previous_old_line == owner.end_line,
            "added_indent_deeper_than_owner_header": _added_declarations_deeper_than_owner(block, owner),
        }
    )
    return data


def _line_inside_owner(line: int | None, owner: CodeChunk) -> bool | None:
    if line is None:
        return None
    return owner.start_line <= line <= owner.end_line


def _added_declarations_deeper_than_owner(block: Any, owner: CodeChunk) -> bool:
    header_indent = _chunk_header_indent(owner)
    for classified in _classified_added_declarations(block, [owner]):
        if classified.declaration.indent <= header_indent:
            return False
    return True


def _classification_label(role: str) -> str:
    if role == DECLARATION_ROLE_LOCAL:
        return "local declaration"
    return "other"


def _why_removed(role: str, owner: CodeChunk | None, block: Any) -> str:
    if role == DECLARATION_ROLE_LOCAL and owner is not None:
        anchors = _base_side_anchors(block, owner)
        if anchors["boundary_inside_owner"]:
            return "The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol."
        if anchors["previous_anchor_is_owner_end"] and anchors["added_indent_deeper_than_owner_header"]:
            return "The insertion is immediately after the existing function/method end line with body indentation; it is treated as a tail insertion into that existing symbol."
        return "Base-side anchors identify an existing function/method owner; the added declaration is local to that owner."
    return "Current policy no longer classifies this added declaration as a formal top-level/class-level symbol; human review should verify the suppression."


def _insertion_type(hunk: DiffHunk, block: Any, declarations: list[dict[str, Any]]) -> str:
    if hunk.old_touched_lines():
        return "mixed"
    if any(item["base_side_anchors"].get("previous_anchor_is_owner_end") for item in declarations):
        return "tail insertion"
    if hunk.is_pure_insertion():
        return "pure insertion"
    return "other"


def _status_transition_reason(before: dict[str, Any], after: dict[str, Any], symbols: list[GoldSymbol]) -> str:
    if before["symbol_gold_status"] == after["symbol_gold_status"]:
        return "symbol_gold_status unchanged"
    if after["symbol_gold_status"] == "complete":
        return "Removed local-declaration no_base evidence left only reliable function/method/class gold symbols."
    if after["symbol_gold_status"] == "partial" and symbols:
        return "Removed local-declaration no_base evidence, but other missing-symbol evidence remains."
    return "symbol_gold_status changed after local-declaration no_base suppression."


def _render_evidence(index: int, evidence: dict[str, Any]) -> list[str]:
    lines = [
        f"#### Evidence {index}: `{evidence['file_path']}`",
        "",
        f"- hunk_header: `{evidence['hunk_header']}`",
        f"- insertion_type: `{evidence['insertion_type']}`",
        f"- current_mapped_symbols: {_format_symbols(evidence['current_mapped_symbols'])}",
        f"- current_no_base_reasons: {_format_values(evidence['current_no_base_reasons'])}",
        "",
        "Added declarations whose previous no_base status was removed:",
        "",
    ]
    for declaration in evidence["added_declarations"]:
        owner = declaration["base_enclosing_formal_symbol"]
        anchors = declaration["base_side_anchors"]
        lines.extend(
            [
                f"- {declaration['kind']} `{declaration['name']}` "
                f"indent={declaration['indent']} scope=`{declaration['scope']}`",
                f"  - classification_after_fix2: {declaration['classification_after_fix2']}",
                f"  - previous_no_base_reason: {declaration['previous_no_base_reason']}",
                f"  - base_side_anchors: previous={anchors['previous_old_line']} next={anchors['next_old_line']} boundary={anchors['boundary']}",
                f"  - anchors_inside_owner: previous={anchors['previous_anchor_inside_owner']} "
                f"next={anchors['next_anchor_inside_owner']} boundary={anchors['boundary_inside_owner']}",
                f"  - base_enclosing_formal_symbol: {_format_owner(owner)}",
                f"  - why_no_base_is_now_removed: {declaration['why_no_base_is_now_removed']}",
                f"  - requires_human_review: {declaration['requires_human_review']}",
            ]
        )
    lines.extend(["", "Unified diff hunk:", "", "```diff"])
    lines.extend(evidence["hunk"])
    lines.extend(["```", ""])
    return lines


def _format_owner(owner: dict[str, Any] | None) -> str:
    if owner is None:
        return "none"
    return (
        f"`{owner['file']}` `{owner['symbol']}` {owner['chunk_type']} "
        f"{owner['start_line']}-{owner['end_line']}"
    )


def _format_symbols(symbols: list[dict[str, Any]]) -> str:
    if not symbols:
        return "none"
    return ", ".join(f"`{item['symbol']}` {item['symbol_type']} {item['start_line']}-{item['end_line']}" for item in symbols)


def _format_values(values: list[str]) -> str:
    if not values:
        return "none"
    return "; ".join(values)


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


def _owner_dict(owner: CodeChunk | None) -> dict[str, Any] | None:
    if owner is None:
        return None
    return {
        "file": owner.file_path,
        "symbol": owner.symbol,
        "chunk_type": owner.chunk_type,
        "start_line": owner.start_line,
        "end_line": owner.end_line,
    }


def _symbol_dict(symbol: GoldSymbol) -> dict[str, Any]:
    return symbol.to_dict()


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
