from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.mixed_hunk_audit import (  # noqa: E402
    DEFAULT_BEFORE_SNAPSHOT_PATH,
    DEFAULT_DEV30_DATASET_PATH,
    DEFAULT_IMPACT_PATH,
    DEFAULT_OUTPUT_JSONL,
    DEFAULT_OUTPUT_MD,
    DEFAULT_OUTPUT_SUMMARY,
    DEFAULT_SELECTION_SUMMARY_PATH,
    build_mixed_hunk_fix_audit,
    load_source_rows_for_audit,
    write_mixed_hunk_fix_audit,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build Phase 6B.1 mixed-hunk fix human-audit artifacts.")
    parser.add_argument("--input-jsonl")
    parser.add_argument("--input-parquet")
    parser.add_argument("--impact", default=str(DEFAULT_IMPACT_PATH))
    parser.add_argument("--before-snapshot", default=str(DEFAULT_BEFORE_SNAPSHOT_PATH))
    parser.add_argument("--selection-summary", default=str(DEFAULT_SELECTION_SUMMARY_PATH))
    parser.add_argument("--dev30-dataset", default=str(DEFAULT_DEV30_DATASET_PATH))
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--git-timeout", type=int, default=300)
    parser.add_argument("--file-timeout", type=int, default=120)
    parser.add_argument("--output-md", default=str(DEFAULT_OUTPUT_MD))
    parser.add_argument("--output-jsonl", default=str(DEFAULT_OUTPUT_JSONL))
    parser.add_argument("--output-summary", default=str(DEFAULT_OUTPUT_SUMMARY))
    return parser


def main() -> int:
    args = build_parser().parse_args()
    rows = load_source_rows_for_audit(args.input_jsonl, args.input_parquet)
    audit = build_mixed_hunk_fix_audit(
        impact_path=args.impact,
        before_snapshot_path=args.before_snapshot,
        source_rows=rows,
        cache_dir=args.cache_dir,
        git_timeout=args.git_timeout,
        file_timeout=args.file_timeout,
        selection_summary_path=args.selection_summary,
        dev30_dataset_path=args.dev30_dataset,
    )
    artifacts = write_mixed_hunk_fix_audit(
        audit,
        output_md=args.output_md,
        output_jsonl=args.output_jsonl,
        output_summary=args.output_summary,
    )
    summary = audit["summary"]
    print(f"markdown: {artifacts['markdown']}")
    print(f"jsonl: {artifacts['jsonl']}")
    print(f"summary: {artifacts['summary']}")
    print(f"affected_task_count: {summary['affected_task_count']}")
    print(f"status_changed_task_count: {summary['status_changed_task_count']}")
    print(f"selected_120_affected: {summary['selected_120_affected']}")
    print(f"selected_120_status_changed: {summary['selected_120_status_changed']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
