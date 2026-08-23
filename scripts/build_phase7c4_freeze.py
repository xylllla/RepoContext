from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.evaluation.phase7c4 import (  # noqa: E402
    DEFAULT_INPUT_PATHS,
    EXPECTED_TEST_PATH,
    build_phase7c4_bundle,
    write_phase7c4_artifacts,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Freeze the final RepoContext-v1 method without running retrieval."
    )
    parser.add_argument("--output-dir", default="data/phase7c4")
    parser.add_argument(
        "--test-path",
        default=EXPECTED_TEST_PATH,
        help="Literal locked Phase 8 Test90 path; this file is never opened by this builder.",
    )
    for key, default in DEFAULT_INPUT_PATHS.items():
        parser.add_argument(f"--{key.replace('_', '-')}", default=default)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    input_paths = {
        key: getattr(args, key)
        for key in DEFAULT_INPUT_PATHS
    }
    bundle = build_phase7c4_bundle(input_paths, test_path=args.test_path)
    artifacts = write_phase7c4_artifacts(args.output_dir, bundle)
    for name, path in artifacts.items():
        print(f"{name}: {path}")
    manifest = bundle["repocontext_v1_final_manifest"]
    print(
        "repocontext_v1_method_fingerprint_sha256="
        f"{manifest['repocontext_v1_method_fingerprint_sha256']}"
    )
    print("decision=freeze_repocontext_v1")
    print("selected_configuration_id=G8")
    print("test90_accessed=false")
    print("retrieval_executed=false")
    print("PHASE 7C.4 COMPLETE")
    print("REPOCONTEXT-V1 FINAL METHOD FROZEN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
