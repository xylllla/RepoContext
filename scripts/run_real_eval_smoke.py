from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.schema import load_dataset_instances_jsonl  # noqa: E402
from repo_context.evaluation import evaluate_methods  # noqa: E402
from repo_context.evaluation.report import write_evaluation_artifacts  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run real RepoContext evaluation smoke tests.")
    parser.add_argument("--dataset", default="data/pilot_v2/swebench_pilot.jsonl")
    parser.add_argument("--output-dir", default="data/eval_smoke")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--methods", nargs="+", default=["random", "path", "bm25", "structure"])
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--git-timeout", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--instance-id", default=None)
    parser.add_argument("--dense-cache-dir", default="data/cache/embeddings")
    parser.add_argument("--dense-batch-size", type=int, default=32)
    parser.add_argument("--dense-device", default=None)
    parser.add_argument("--dense-model-id", default="nomic-ai/CodeRankEmbed")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    instances = load_dataset_instances_jsonl(args.dataset)
    if args.instance_id:
        instances = [instance for instance in instances if instance.instance_id == args.instance_id]
    if args.limit is not None:
        instances = instances[: args.limit]
    results = evaluate_methods(
        instances,
        methods=args.methods,
        cache_dir=args.cache_dir,
        top_k=args.top_k,
        git_timeout=args.git_timeout,
        seed=args.seed,
        dense_cache_dir=args.dense_cache_dir,
        dense_batch_size=args.dense_batch_size,
        dense_device=args.dense_device,
        dense_model_id=args.dense_model_id,
    )
    artifacts = write_evaluation_artifacts(results, args.output_dir)
    for name, path in artifacts.items():
        print(f"{name}: {path}")
    for method, result in results.items():
        aggregate = result["aggregate"]
        print(f"{method}: task_count={aggregate['task_count']}")
        print(f"{method}: file={aggregate['file']}")
        print(f"{method}: symbol_complete={aggregate['symbol_complete']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
