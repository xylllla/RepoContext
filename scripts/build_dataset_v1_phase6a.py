from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.sampling import (  # noqa: E402
    DATASET_V1_OUTPUT_DIR,
    DEV_TARGET,
    MAX_TASKS_PER_REPO,
    SELECTION_TARGET,
    load_source_rows,
    run_phase6a,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build Phase 6A dataset sampling and split protocol artifacts.")
    parser.add_argument("--input-jsonl", help="Local SWE-bench-like JSONL file. Avoids dataset package/network access.")
    parser.add_argument("--input-parquet", help="Local SWE-bench Verified parquet file from the HuggingFace cache.")
    parser.add_argument("--dataset-name", default="princeton-nlp/SWE-bench_Verified")
    parser.add_argument("--split", default="test")
    parser.add_argument("--output-dir", default=str(DATASET_V1_OUTPUT_DIR))
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--git-timeout", type=int, default=300)
    parser.add_argument("--file-timeout", type=int, default=120)
    parser.add_argument("--progress-every", type=int, default=25)
    parser.add_argument("--target", type=int, default=SELECTION_TARGET)
    parser.add_argument("--dev-target", type=int, default=DEV_TARGET)
    parser.add_argument("--max-tasks-per-repo", type=int, default=MAX_TASKS_PER_REPO)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        rows = load_source_rows(
            input_jsonl=args.input_jsonl,
            input_parquet=args.input_parquet,
            dataset_name=args.dataset_name,
            split=args.split,
        )
    except Exception as exc:
        output = Path(args.output_dir)
        output.mkdir(parents=True, exist_ok=True)
        blocker = output / "build_blocked.txt"
        blocker.write_text(
            "Phase 6A blocked before source-row processing.\n"
            f"Reason: {exc}\n"
            "Provide --input-jsonl with official local SWE-bench Verified rows, or fix local dataset access.\n",
            encoding="utf-8",
        )
        print(f"blocked: {exc}")
        print(f"wrote {blocker}")
        return 2

    result = run_phase6a(
        rows,
        output_dir=args.output_dir,
        cache_dir=args.cache_dir,
        git_timeout=args.git_timeout,
        file_timeout=args.file_timeout,
        progress_every=args.progress_every,
        target=args.target,
        dev_target=args.dev_target,
        max_tasks_per_repo=args.max_tasks_per_repo,
    )
    output = Path(args.output_dir)
    print(f"source_inventory: {output / 'source_inventory.json'}")
    print(f"eligibility: {output / 'eligibility.jsonl'}")
    print(f"eligibility_summary: {output / 'eligibility_summary.json'}")
    print(f"candidate_pool: {output / 'candidate_pool.jsonl'}")
    print(f"selection_summary: {output / 'selection_summary.json'}")
    print(f"proposed_split: {output / 'proposed_split.json'}")
    if result.dev30_result is not None:
        print(f"dev30: {output / 'dev30'}")
    if not result.ok:
        blockers = list(result.selection.blockers)
        if result.split is not None:
            blockers.extend(result.split.blockers)
        print(f"blocked: {blockers}")
        return 1
    print("Phase 6A dataset protocol build: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
