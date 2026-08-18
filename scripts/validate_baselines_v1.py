from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.evaluation.baseline_manifest import validate_baseline_manifest  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate the frozen Baseline Suite v1 manifest.")
    parser.add_argument("--manifest", default="experiments/baselines_v1_manifest.json")
    parser.add_argument("--repo-root", default=str(ROOT))
    return parser


def main() -> int:
    args = build_parser().parse_args()
    result = validate_baseline_manifest(args.manifest, repo_root=args.repo_root)
    for warning in result.warnings:
        print(f"WARNING: {warning}")
    if not result.ok:
        print("Baseline Suite v1 validation: FAIL")
        for error in result.errors:
            print(f"ERROR: {error}")
        return 1
    print("Baseline Suite v1 validation: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
