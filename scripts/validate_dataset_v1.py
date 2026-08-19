from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.finalize import validate_dataset_v1  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate frozen RepoContext dataset v1 artifacts.")
    parser.add_argument("--final-dir", default="data/dataset_v1/final")
    parser.add_argument("--dataset-root", default="data/dataset_v1")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument(
        "--skip-candidate-scope",
        action="store_true",
        help="Skip checking that gold files/symbols are present in the cached base repositories.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    result = validate_dataset_v1(
        final_dir=args.final_dir,
        dataset_root=args.dataset_root,
        cache_dir=args.cache_dir,
        check_candidate_scope=not args.skip_candidate_scope,
    )
    if result["ok"]:
        print("Dataset v1 validation: PASS")
        return 0
    print("Dataset v1 validation: FAIL")
    for error in result["errors"]:
        print(f"ERROR: {error}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
