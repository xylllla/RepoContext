from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.finalize import build_final_dataset_v1  # noqa: E402
from repo_context.dataset.sampling import load_source_rows  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build the frozen RepoContext dataset v1 artifacts.")
    parser.add_argument("--input-jsonl", default=None)
    parser.add_argument("--input-parquet", default=None)
    parser.add_argument("--selection-summary", default="data/dataset_v1/selection_summary.json")
    parser.add_argument("--proposed-split", default="data/dataset_v1/proposed_split.json")
    parser.add_argument("--dev30-dir", default="data/dataset_v1/dev30")
    parser.add_argument("--output-dir", default="data/dataset_v1/final")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--git-timeout", type=int, default=300)
    parser.add_argument("--file-timeout", type=int, default=120)
    parser.add_argument("--dataset-name", default="princeton-nlp/SWE-bench_Verified")
    parser.add_argument("--split", default="test")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    rows = load_source_rows(
        input_jsonl=args.input_jsonl,
        input_parquet=args.input_parquet,
        dataset_name=args.dataset_name,
        split=args.split,
    )
    report = build_final_dataset_v1(
        rows,
        selection_summary_path=args.selection_summary,
        proposed_split_path=args.proposed_split,
        dev30_dir=args.dev30_dir,
        output_dir=args.output_dir,
        cache_dir=args.cache_dir,
        git_timeout=args.git_timeout,
        file_timeout=args.file_timeout,
    )
    print(f"requested: {report.requested}")
    print(f"accepted: {report.accepted}")
    print(f"filtered: {len(report.filtered)}")
    print(f"missing: {len(report.missing)}")
    for name, path in sorted(report.artifacts.items()):
        print(f"{name}: {path}")
    if report.filtered:
        for item in report.filtered[:20]:
            print(f"FILTERED {item['instance_id']}: {item['reason']} {item.get('detail', '')}")
    if report.missing:
        for instance_id in report.missing[:20]:
            print(f"MISSING {instance_id}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
