from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.swebench import (  # noqa: E402
    build_pilot,
    load_rows_from_huggingface,
    load_rows_from_jsonl,
    write_pilot_artifacts,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build a small RepoContext SWE-bench pilot dataset.")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--output", default="data/pilot_v2/swebench_pilot.jsonl")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--input-jsonl", help="Local SWE-bench-like JSONL file. Avoids network/data package access.")
    parser.add_argument("--dataset-name", default="princeton-nlp/SWE-bench_Verified")
    parser.add_argument("--split", default="test")
    parser.add_argument("--git-timeout", type=int, default=300)
    parser.add_argument("--min-repositories", type=int, default=5)
    parser.add_argument("--max-tasks-per-repo", type=int, default=2)
    parser.add_argument("--no-diverse-sampling", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    try:
        if args.input_jsonl:
            rows = load_rows_from_jsonl(args.input_jsonl)
        else:
            rows = load_rows_from_huggingface(args.dataset_name, args.split)
    except Exception as exc:
        blocker = output.parent / "build_blocked.txt"
        blocker.write_text(
            "SWE-bench pilot build blocked before row processing.\n"
            f"Reason: {exc}\n"
            "Pass --input-jsonl with real SWE-bench rows, or install/configure the required data access.\n",
            encoding="utf-8",
        )
        print(f"blocked: {exc}")
        print(f"wrote {blocker}")
        return 2

    result = build_pilot(
        rows,
        limit=args.limit,
        cache_dir=args.cache_dir,
        git_timeout=args.git_timeout,
        diverse_sampling=not args.no_diverse_sampling,
        max_tasks_per_repo=args.max_tasks_per_repo,
    )
    artifacts = write_pilot_artifacts(result, output)
    for name, path in artifacts.items():
        print(f"{name}: {path}")
    print(result.summary_dict())
    repositories = result.summary_dict()["repositories_represented"]
    if len(result.accepted) < args.limit or len(repositories) < args.min_repositories:
        blocker = output.parent / "build_blocked.txt"
        blocker.write_text(
            "SWE-bench pilot_v2 build did not meet repository-diverse acceptance criteria.\n"
            f"accepted={len(result.accepted)} requested={args.limit}\n"
            f"repositories={len(repositories)} required={args.min_repositories}\n"
            f"max_tasks_per_repo={args.max_tasks_per_repo}\n"
            f"filter_reason_counts={result.summary_dict()['filter_reason_counts']}\n",
            encoding="utf-8",
        )
        print(
            f"blocked: accepted {len(result.accepted)}/{args.limit}, "
            f"repositories {len(repositories)}/{args.min_repositories}; see {blocker}"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
