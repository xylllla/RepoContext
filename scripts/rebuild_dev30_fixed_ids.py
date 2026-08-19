from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.schema import load_dataset_instances_jsonl  # noqa: E402
from repo_context.dataset.sampling import load_source_rows, scan_eligibility  # noqa: E402
from repo_context.dataset.swebench import PilotBuildResult, write_pilot_artifacts  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rebuild Dev30 artifacts while preserving the existing task IDs/order.")
    parser.add_argument("--input-jsonl")
    parser.add_argument("--input-parquet")
    parser.add_argument("--current-dataset", default="data/dataset_v1/dev30/dataset.jsonl")
    parser.add_argument("--output", default="data/dataset_v1/dev30/dataset.jsonl")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--git-timeout", type=int, default=300)
    parser.add_argument("--file-timeout", type=int, default=120)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    current_dataset = Path(args.current_dataset)
    old_dataset_sha = _sha256_file(current_dataset)
    old_review = current_dataset.parent / "review.md"
    old_review_sha = _sha256_file(old_review) if old_review.exists() else None

    current_instances = load_dataset_instances_jsonl(current_dataset)
    ids = [instance.instance_id for instance in current_instances]
    source_rows = load_source_rows(input_jsonl=args.input_jsonl, input_parquet=args.input_parquet)
    rows_by_id = {str(row["instance_id"]): row for row in source_rows}
    missing = [instance_id for instance_id in ids if instance_id not in rows_by_id]
    if missing:
        raise SystemExit(f"missing source rows for Dev30 IDs: {missing}")

    ordered_rows = [rows_by_id[instance_id] for instance_id in ids]
    scan = scan_eligibility(
        ordered_rows,
        cache_dir=args.cache_dir,
        git_timeout=args.git_timeout,
        file_timeout=args.file_timeout,
    )
    if scan.filtered:
        filtered = [item.__dict__ for item in scan.filtered]
        raise SystemExit("Dev30 rebuild produced filtered rows: " + json.dumps(filtered, ensure_ascii=False, sort_keys=True))
    if [accepted.instance.instance_id for accepted in scan.accepted] != ids:
        raise SystemExit("Dev30 rebuild changed task ordering")

    result = PilotBuildResult(
        scanned=len(ordered_rows),
        processed=len(ordered_rows),
        accepted=scan.accepted,
        filtered=[],
        source_fields=scan.source_fields,
    )
    artifacts = write_pilot_artifacts(result, args.output)
    new_dataset_sha = _sha256_file(Path(args.output))
    new_review_sha = _sha256_file(artifacts["review"])
    print(f"dataset: {artifacts['jsonl']}")
    print(f"review: {artifacts['review']}")
    print(f"old_dataset_sha256: {old_dataset_sha}")
    print(f"new_dataset_sha256: {new_dataset_sha}")
    if old_review_sha is not None:
        print(f"old_review_sha256: {old_review_sha}")
    print(f"new_review_sha256: {new_review_sha}")
    print(f"task_count: {len(scan.accepted)}")
    return 0


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
