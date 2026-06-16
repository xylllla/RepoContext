#!/usr/bin/env bash
set -euo pipefail

REPO=${1:-examples/toy_repo}
DATASET=${2:-experiments/toy_queries.jsonl}
TOPK=${3:-3}

for METHOD in random path bm25 structure; do
  echo "=============================="
  python -m repo_context.cli eval --repo "$REPO" --dataset "$DATASET" --method "$METHOD" --top-k "$TOPK"
done
