from __future__ import annotations

import argparse
import json
from pathlib import Path

from .index import RepoIndex
from .metrics import QueryExample, hit_at_k, mrr_at_k
from .retrievers import make_retriever


def cmd_retrieve(args: argparse.Namespace) -> None:
    index = RepoIndex.build(args.repo)
    retriever = make_retriever(
        args.method,
        index,
        seed=args.seed,
        dense_cache_dir=args.dense_cache_dir,
        dense_batch_size=args.dense_batch_size,
        dense_device=args.dense_device,
        dense_model_id=args.dense_model_id,
    )
    results = retriever.retrieve(args.query, top_k=args.top_k)
    print(f"Indexed {len(index)} chunks from {Path(args.repo).resolve()}")
    print(f"Query: {args.query}")
    print(f"Method: {args.method}\n")
    for rank, result in enumerate(results, start=1):
        c = result.chunk
        print(f"#{rank} score={result.score:.4f} {c.compact_header()}")
        print(f"signals={result.explanation}")
        preview = "\n".join(c.text.strip().splitlines()[:8])
        print(preview)
        print("-" * 80)


def load_dataset(path: str | Path) -> list[QueryExample]:
    examples: list[QueryExample] = []
    with Path(path).open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item = json.loads(line)
            examples.append(
                QueryExample(
                    query=item["query"],
                    gold_files=item.get("gold_files", []),
                    gold_symbols=item.get("gold_symbols", []),
                )
            )
    return examples


def cmd_eval(args: argparse.Namespace) -> None:
    index = RepoIndex.build(args.repo)
    retriever = make_retriever(
        args.method,
        index,
        seed=args.seed,
        dense_cache_dir=args.dense_cache_dir,
        dense_batch_size=args.dense_batch_size,
        dense_device=args.dense_device,
        dense_model_id=args.dense_model_id,
    )
    examples = load_dataset(args.dataset)
    recalls = []
    mrrs = []
    failures = []
    for ex in examples:
        results = retriever.retrieve(ex.query, top_k=args.top_k)
        r = hit_at_k(results, ex, args.top_k, mode="any")
        s = hit_at_k(results, ex, args.top_k, mode="symbol")
        m = mrr_at_k(results, ex, args.top_k, mode="any")
        sm = mrr_at_k(results, ex, args.top_k, mode="symbol")
        recalls.append((r, s))
        mrrs.append((m, sm))
        if r == 0:
            failures.append((ex, results[: min(3, len(results))]))

    recall = sum(x[0] for x in recalls) / max(1, len(recalls))
    symbol_hit = sum(x[1] for x in recalls) / max(1, len(recalls))
    mrr = sum(x[0] for x in mrrs) / max(1, len(mrrs))
    symbol_mrr = sum(x[1] for x in mrrs) / max(1, len(mrrs))
    print(f"method={args.method}")
    print(f"repo={Path(args.repo).resolve()}")
    print(f"dataset={args.dataset}")
    print(f"queries={len(examples)} chunks={len(index)} top_k={args.top_k}")
    print(f"Hit@{args.top_k}={recall:.4f}")
    print(f"SymbolHit@{args.top_k}={symbol_hit:.4f}")
    print(f"MRR@{args.top_k}={mrr:.4f}")
    print(f"SymbolMRR@{args.top_k}={symbol_mrr:.4f}")
    if args.show_failures and failures:
        print("\nFailures:")
        for ex, results in failures:
            print(f"query={ex.query}")
            print(f"gold_files={ex.gold_files} gold_symbols={ex.gold_symbols}")
            print("top_results=" + ", ".join(r.chunk.compact_header() for r in results))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="repocontext")
    sub = parser.add_subparsers(dest="command", required=True)

    retrieve = sub.add_parser("retrieve", help="retrieve repository context for a query")
    retrieve.add_argument("--repo", required=True)
    retrieve.add_argument("--query", required=True)
    retrieve.add_argument(
        "--method",
        default="structure",
        choices=["random", "path", "bm25", "structure", "repocontext", "dense", "dense_coderank", "hybrid", "hybrid_rrf"],
    )
    retrieve.add_argument("--top-k", type=int, default=5)
    retrieve.add_argument("--seed", type=int, default=42)
    _add_dense_args(retrieve)
    retrieve.set_defaults(func=cmd_retrieve)

    evaluate = sub.add_parser("eval", help="evaluate retrieval against jsonl gold labels")
    evaluate.add_argument("--repo", required=True)
    evaluate.add_argument("--dataset", required=True)
    evaluate.add_argument(
        "--method",
        default="structure",
        choices=["random", "path", "bm25", "structure", "repocontext", "dense", "dense_coderank", "hybrid", "hybrid_rrf"],
    )
    evaluate.add_argument("--top-k", type=int, default=5)
    evaluate.add_argument("--seed", type=int, default=42)
    _add_dense_args(evaluate)
    evaluate.add_argument("--show-failures", action="store_true")
    evaluate.set_defaults(func=cmd_eval)
    return parser


def _add_dense_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dense-cache-dir", default="data/cache/embeddings")
    parser.add_argument("--dense-batch-size", type=int, default=32)
    parser.add_argument("--dense-device", default=None)
    parser.add_argument("--dense-model-id", default="nomic-ai/CodeRankEmbed")


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
