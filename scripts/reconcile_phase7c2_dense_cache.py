from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dense import DENSE_MODEL_ID, SentenceTransformerEmbeddingBackend  # noqa: E402
from repo_context.evaluation.evaluator import prepare_evaluation_case  # noqa: E402
from repo_context.evaluation.phase7a import audit_dense_cache  # noqa: E402
from repo_context.evaluation.phase7b import sha256_file  # noqa: E402
from repo_context.evaluation.phase7c2 import (  # noqa: E402
    EXPECTED_DEV_TASK_COUNT,
    FROZEN_EVIDENCE_SHA256,
    combine_dense_cache_audits,
    load_phase7c2_dev30,
    reconcile_cross_platform_symlink_cache,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reconcile frozen Linux Dense caches with audited Windows symlink fallbacks."
    )
    parser.add_argument("--dataset", default="data/dataset_v1/final/dev.jsonl")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--dense-cache-dir", default="data/cache/embeddings")
    parser.add_argument("--phase7a-cache-audit", default="data/phase7a/dense_cache_audit.json")
    parser.add_argument("--phase7a-evidence", default="data/phase7b/phase7a_evidence_manifest.json")
    parser.add_argument("--output", default="data/phase7c2/cache_reconciliation.json")
    parser.add_argument("--dense-device", default="cpu")
    parser.add_argument("--dense-model-id", default=DENSE_MODEL_ID)
    parser.add_argument("--dense-batch-size", type=int, default=2)
    parser.add_argument("--git-timeout", type=int, default=1800)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if sha256_file(args.phase7a_evidence) != FROZEN_EVIDENCE_SHA256:
        raise RuntimeError("Phase 7A evidence manifest SHA-256 mismatch.")
    instances = load_phase7c2_dev30(args.dataset)
    frozen_audit = json.loads(Path(args.phase7a_cache_audit).read_text(encoding="utf-8"))
    frozen_by_id = {record["instance_id"]: record for record in frozen_audit["records"]}
    backend = SentenceTransformerEmbeddingBackend(
        model_id=args.dense_model_id,
        device=args.dense_device,
    )

    records = []
    final_audits = []
    for number, instance in enumerate(instances, start=1):
        case = prepare_evaluation_case(
            instance,
            cache_dir=args.cache_dir,
            git_timeout=args.git_timeout,
        )
        before = audit_dense_cache([case], backend, args.dense_cache_dir)
        if not before.ok:
            source = frozen_by_id[instance.instance_id]
            records.append(
                reconcile_cross_platform_symlink_cache(
                    case,
                    backend,
                    source_cache_path=source["cache_path"],
                    target_cache_dir=args.dense_cache_dir,
                    batch_size=args.dense_batch_size,
                )
            )
        after = audit_dense_cache([case], backend, args.dense_cache_dir)
        if not after.ok:
            raise RuntimeError(f"Dense cache remains invalid for {instance.instance_id}")
        final_audits.append(after)
        print(f"{number:02d}/30 {instance.instance_id} valid", flush=True)

    final = combine_dense_cache_audits(final_audits)
    if (
        final.dense_cache_valid_tasks != EXPECTED_DEV_TASK_COUNT
        or final.fingerprint_mismatch_instance_ids
    ):
        raise RuntimeError("Reconciled Dense cache audit did not reach 30/30.")
    payload = {
        "phase": "7C.2 pre-grid cache reconciliation",
        "status": "PASS",
        "source_phase7a_cache_audit": args.phase7a_cache_audit,
        "source_phase7a_evidence_manifest_sha256": FROZEN_EVIDENCE_SHA256,
        "reconciled_task_count": len(records),
        "total_reused_frozen_embedding_rows": sum(
            record["reused_frozen_embedding_rows"] for record in records
        ),
        "total_newly_encoded_embedding_rows": sum(
            record["newly_encoded_embedding_rows"] for record in records
        ),
        "records": records,
        "final_dense_cache_audit": {
            "valid_tasks": final.dense_cache_valid_tasks,
            "task_count": len(final.records),
            "fingerprint_mismatch_instance_ids": final.fingerprint_mismatch_instance_ids,
        },
        "test90_accessed": False,
        "retrieval_metrics_computed": False,
        "candidate_universe_changed": False,
        "dense_or_hybrid_semantics_changed": False,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"cache_reconciliation: {output}")
    print(f"dense_cache_valid_tasks={final.dense_cache_valid_tasks}/{len(final.records)}")
    print(f"newly_encoded_embedding_rows={payload['total_newly_encoded_embedding_rows']}")
    print("retrieval_metrics_computed=false")
    print("test90_accessed=false")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
