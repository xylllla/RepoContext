from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.sampling import load_source_rows, scan_eligibility  # noqa: E402

IMPACT_FIELDS = (
    "gold_edit_files",
    "gold_edit_symbols",
    "symbol_gold_status",
    "patch_metadata.no_base_symbol_edits",
    "patch_metadata.symbol_unavailable_edits",
    "patch_metadata.unresolved_hunks",
    "difficulty",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build before/after impact data for the mixed-hunk declaration fix.")
    parser.add_argument("--mode", choices=["snapshot", "compare"], required=True)
    parser.add_argument("--input-jsonl")
    parser.add_argument("--input-parquet")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--git-timeout", type=int, default=300)
    parser.add_argument("--file-timeout", type=int, default=120)
    parser.add_argument("--progress-every", type=int, default=50)
    parser.add_argument("--before")
    parser.add_argument("--output", required=True)
    parser.add_argument("--selection-summary", default="data/dataset_v1/selection_summary.json")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.mode == "snapshot":
        snapshot = build_snapshot(args)
        _write_json(Path(args.output), snapshot)
        print(f"snapshot: {args.output}")
        print(f"total_tasks: {snapshot['total_tasks']}")
        print(f"accepted: {snapshot['accepted']}")
        print(f"filtered: {snapshot['filtered']}")
        return 0

    if not args.before:
        raise SystemExit("--before is required for compare mode")
    before = _read_json(Path(args.before))
    after = build_snapshot(args)
    impact = compare_snapshots(
        before,
        after,
        selection_summary_path=Path(args.selection_summary),
    )
    _write_json(Path(args.output), impact)
    print(f"impact: {args.output}")
    print(f"total_tasks: {impact['total_tasks']}")
    print(f"accepted_before_after: {impact['accepted_before']} -> {impact['accepted_after']}")
    print(f"affected_task_count: {impact['affected_task_count']}")
    no_base_directional = impact.get("directional_changes", {}).get("patch_metadata.no_base_symbol_edits", {})
    if no_base_directional:
        print(f"no_base_increased: {len(no_base_directional['increased'])}")
        print(f"no_base_decreased: {len(no_base_directional['decreased'])}")
    return 0


def build_snapshot(args: argparse.Namespace) -> dict[str, Any]:
    rows = load_source_rows(input_jsonl=args.input_jsonl, input_parquet=args.input_parquet)
    result = scan_eligibility(
        rows,
        cache_dir=args.cache_dir,
        git_timeout=args.git_timeout,
        file_timeout=args.file_timeout,
        progress_every=args.progress_every,
    )
    tasks: dict[str, Any] = {}
    for accepted in result.accepted:
        instance = accepted.instance
        tasks[instance.instance_id] = {
            "status": "accepted",
            "repo": instance.repo,
            "base_commit": instance.base_commit,
            "gold_edit_files": list(instance.gold_edit_files),
            "gold_edit_symbols": [symbol.to_dict() for symbol in instance.gold_edit_symbols],
            "symbol_gold_status": instance.symbol_gold_status,
            "patch_metadata": instance.patch_metadata.to_dict(),
            "difficulty": instance.difficulty.to_dict(),
        }
    for filtered in result.filtered:
        tasks[filtered.instance_id] = {
            "status": "filtered",
            "repo": filtered.repo,
            "base_commit": filtered.base_commit,
            "filter_reason": filtered.reason,
            "detail": filtered.detail,
        }
    return {
        "total_tasks": len(rows),
        "accepted": len(result.accepted),
        "filtered": len(result.filtered),
        "tasks": tasks,
    }


def compare_snapshots(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    selection_summary_path: Path,
) -> dict[str, Any]:
    before_tasks = before["tasks"]
    after_tasks = after["tasks"]
    categories: dict[str, list[str]] = {field: [] for field in IMPACT_FIELDS}
    categories["status"] = []
    directional_changes = {
        "patch_metadata.no_base_symbol_edits": {
            "increased": [],
            "decreased": [],
        }
    }
    task_changes: dict[str, Any] = {}
    all_ids = sorted(set(before_tasks) | set(after_tasks))
    for instance_id in all_ids:
        old = before_tasks.get(instance_id)
        new = after_tasks.get(instance_id)
        changes: dict[str, Any] = {}
        if old is None or new is None or old.get("status") != new.get("status"):
            categories["status"].append(instance_id)
            changes["status"] = {"before": old.get("status") if old else None, "after": new.get("status") if new else None}
            task_changes[instance_id] = changes
            continue
        if old.get("status") != "accepted":
            continue
        for field in IMPACT_FIELDS:
            old_value = _field_value(old, field)
            new_value = _field_value(new, field)
            if old_value != new_value:
                categories[field].append(instance_id)
                changes[field] = {"before": old_value, "after": new_value}
                if field == "patch_metadata.no_base_symbol_edits":
                    if new_value > old_value:
                        directional_changes[field]["increased"].append(instance_id)
                    elif new_value < old_value:
                        directional_changes[field]["decreased"].append(instance_id)
        if changes:
            task_changes[instance_id] = changes

    selected_ids = _selected_120_ids(selection_summary_path)
    selected_set = set(selected_ids)
    selected_impact = {
        field: [instance_id for instance_id in ids if instance_id in selected_set]
        for field, ids in categories.items()
    }
    selected_directional_impact = {
        field: {
            direction: [instance_id for instance_id in ids if instance_id in selected_set]
            for direction, ids in directions.items()
        }
        for field, directions in directional_changes.items()
    }

    return {
        "total_tasks": after["total_tasks"],
        "accepted_before": before["accepted"],
        "accepted_after": after["accepted"],
        "filtered_before": before["filtered"],
        "filtered_after": after["filtered"],
        "changed_counts": {field: len(ids) for field, ids in categories.items()},
        "affected_instance_ids": categories,
        "directional_changes": directional_changes,
        "affected_task_count": len(task_changes),
        "task_changes": task_changes,
        "selected_120": {
            "task_count": len(selected_ids),
            "affected_instance_ids": selected_impact,
            "directional_changes": selected_directional_impact,
            "symbol_gold_status_changed": selected_impact["symbol_gold_status"],
        },
    }


def _field_value(task: dict[str, Any], field: str) -> Any:
    value: Any = task
    for part in field.split("."):
        value = value[part]
    return value


def _selected_120_ids(path: Path) -> list[str]:
    if not path.exists():
        return []
    data = _read_json(path)
    return [item["instance_id"] for item in data.get("selected_tasks", [])]


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, item: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(item, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
