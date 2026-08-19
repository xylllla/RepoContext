from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.local_declaration_audit import (  # noqa: E402
    DEFAULT_BEFORE_SNAPSHOT_PATH,
    DEFAULT_DEV30_DATASET_PATH,
    DEFAULT_IMPACT_PATH,
    DEFAULT_OUTPUT_JSONL,
    DEFAULT_OUTPUT_MD,
    DEFAULT_OUTPUT_SUMMARY,
    DEFAULT_SELECTION_SUMMARY_PATH,
    build_local_declaration_decrease_audit,
    load_source_rows_for_decrease_audit,
    write_local_declaration_decrease_audit,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build Phase 6B.2 local-declaration no_base decrease audit artifacts.")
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
    rows = load_source_rows_for_decrease_audit(args.input_jsonl, args.input_parquet)
    audit = build_local_declaration_decrease_audit(
        source_rows=rows,
        impact_path=args.impact,
        before_snapshot_path=args.before_snapshot,
        cache_dir=args.cache_dir,
        git_timeout=args.git_timeout,
        file_timeout=args.file_timeout,
        selection_summary_path=args.selection_summary,
        dev30_dataset_path=args.dev30_dataset,
    )
    artifacts = write_local_declaration_decrease_audit(
        audit,
        output_md=args.output_md,
        output_jsonl=args.output_jsonl,
        output_summary=args.output_summary,
    )
    summary = audit["summary"]
    print(f"markdown: {artifacts['markdown']}")
    print(f"jsonl: {artifacts['jsonl']}")
    print(f"summary: {artifacts['summary']}")
    print(f"decreased_task_count: {summary['decreased_task_count']}")
    print(f"selected_120_count: {summary['selected_120_count']}")
    print(f"dev30_count: {summary['dev30_count']}")
    print(f"status_changed_task_count: {summary['status_changed_task_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
