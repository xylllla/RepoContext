from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.evaluation.phase8c import build_phase8c_artifacts  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build locked Phase 8C statistics from frozen Phase 8B artifacts only."
    )
    parser.add_argument("--phase8b-dir", default="data/phase8b")
    parser.add_argument("--dev-evidence", default="data/phase7c4/dev_evidence.json")
    parser.add_argument("--output-dir", default="data/phase8c")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    outputs = build_phase8c_artifacts(
        phase8b_dir=args.phase8b_dir,
        dev_evidence_path=args.dev_evidence,
        output_dir=args.output_dir,
    )
    print("Phase 8C locked statistical analysis: COMPLETE")
    for name, path in outputs.items():
        print(f"{name}: {path.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
