from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dense import DENSE_MODEL_ID, SentenceTransformerEmbeddingBackend  # noqa: E402
from repo_context.evaluation.evaluator import prepare_evaluation_case  # noqa: E402
from repo_context.evaluation.phase7a import (  # noqa: E402
    PHASE7A_METHODS,
    audit_dense_cache,
    build_difficulty_slices,
    build_failure_evidence,
    build_rank_matrix,
    classify_diagnostic_categories,
    collect_frozen_metadata,
    evaluate_prepared_cases,
    load_dev30_dataset,
    verify_candidate_fairness,
    write_phase7a_artifacts,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Phase 7A Dev30 diagnostic evaluation.")
    parser.add_argument("--dataset", default="data/dataset_v1/final/dev.jsonl")
    parser.add_argument("--output-dir", default="data/phase7a")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--dense-cache-dir", default="data/cache/embeddings")
    parser.add_argument("--dense-batch-size", type=int, default=32)
    parser.add_argument("--dense-device", default=None)
    parser.add_argument("--dense-model-id", default=DENSE_MODEL_ID)
    parser.add_argument("--git-timeout", type=int, default=1800)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--top-k", type=int, default=5)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    instances = load_dev30_dataset(args.dataset)
    cases = [
        prepare_evaluation_case(instance, cache_dir=args.cache_dir, git_timeout=args.git_timeout)
        for instance in instances
    ]
    backend = SentenceTransformerEmbeddingBackend(model_id=args.dense_model_id, device=args.dense_device)
    dense_audit = audit_dense_cache(cases, backend, args.dense_cache_dir)
    if not dense_audit.ok:
        print("GPU_REQUIRED: dense cache is missing or invalid for one or more Dev30 tasks.")
        print(f"dense_cache_valid_tasks={dense_audit.dense_cache_valid_tasks}/{len(dense_audit.records)}")
        print("cache_miss_instance_ids=" + ",".join(dense_audit.cache_miss_instance_ids))
        print("fingerprint_mismatch_instance_ids=" + ",".join(dense_audit.fingerprint_mismatch_instance_ids))
        return 2

    results = evaluate_prepared_cases(
        cases,
        PHASE7A_METHODS,
        top_k=args.top_k,
        seed=args.seed,
        dense_backend=backend,
        dense_cache_dir=args.dense_cache_dir,
        dense_batch_size=args.dense_batch_size,
        dense_device=args.dense_device,
        dense_model_id=args.dense_model_id,
    )
    fairness = verify_candidate_fairness(results)
    rank_matrix = build_rank_matrix(results)
    categories = classify_diagnostic_categories(rank_matrix)
    difficulty_slices = build_difficulty_slices(results)
    failure_evidence = build_failure_evidence(cases, results, rank_matrix, categories)
    frozen_metadata = collect_frozen_metadata()
    artifacts = write_phase7a_artifacts(
        output_dir=args.output_dir,
        results=results,
        dense_audit=dense_audit,
        fairness=fairness,
        rank_matrix=rank_matrix,
        categories=categories,
        difficulty_slices=difficulty_slices,
        failure_evidence=failure_evidence,
        frozen_metadata=frozen_metadata,
    )

    for name, path in artifacts.items():
        print(f"{name}: {path}")
    print(f"dense_cache_valid_tasks={dense_audit.dense_cache_valid_tasks}/{len(dense_audit.records)}")
    print(f"candidate_fairness_ok={fairness['ok']}")
    for method in PHASE7A_METHODS:
        aggregate = results[method]["aggregate"]
        print(f"{method}: file={aggregate['file']}")
        print(f"{method}: symbol_complete={aggregate['symbol_complete']}")
    return 0 if fairness["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
