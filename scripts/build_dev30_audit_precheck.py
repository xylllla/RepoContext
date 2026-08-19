from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.audit import (  # noqa: E402
    DEFAULT_DEV30_DATASET,
    DEFAULT_DEV30_DIR,
    DEFAULT_DEV30_REVIEW,
    run_dev30_audit_precheck,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build Phase 6B Dev30 human-audit precheck artifacts.")
    parser.add_argument("--dataset", default=str(DEFAULT_DEV30_DATASET))
    parser.add_argument("--review", default=str(DEFAULT_DEV30_REVIEW))
    parser.add_argument("--output-dir", default=str(DEFAULT_DEV30_DIR))
    return parser


def main() -> int:
    args = build_parser().parse_args()
    result = run_dev30_audit_precheck(
        dataset_path=args.dataset,
        review_path=args.review,
        output_dir=args.output_dir,
    )
    summary = result["precheck"]["summary"]
    artifacts = result["artifacts"]
    print(f"audit_precheck: {artifacts['audit_precheck']}")
    print(f"summary: {artifacts['summary']}")
    print(f"task_count: {summary['task_count']}")
    print(f"repository_counts: {summary['audit_input']['repository_counts']}")
    print(f"dataset_sha256: {summary['audit_input']['dataset_sha256']}")
    print(f"review_sha256: {summary['audit_input']['review_sha256']}")
    print(f"high_priority_review_task_count: {summary['high_priority_review_task_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
