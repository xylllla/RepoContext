# RepoContext

**RepoContext: Structure-aware Code Context Retrieval for AI Programming Agents**

RepoContext is a lightweight retrieval layer for AI coding agents. Given a natural-language task or issue description and a target repository, it retrieves a compact set of relevant files/functions/classes as context for downstream LLM-based editing or code generation.

This repository is designed as a research-style MVP: it includes runnable code, baselines, a structure-aware retrieval method, toy examples, and an evaluation script.

## Motivation

Modern AI coding agents fail when they cannot locate the right repository context. A user request is rarely answered by one isolated snippet: useful evidence is often distributed across file paths, imports, classes, functions, call sites, and neighboring definitions. RepoContext tests a simple hypothesis:

> A retrieval method that combines lexical relevance with code structure signals can retrieve more useful repository context than pure text retrieval under the same context budget.

## MVP Scope

This MVP focuses on **context retrieval**, not full patch generation.

Input:

```bash
python -m repo_context.cli retrieve --repo examples/toy_repo --query "Where is user authentication handled?" --top-k 5
```

Output:

- top-k relevant code chunks
- file path, symbol name, chunk type, line range
- retrieval score and explanation signals

Evaluation:

```bash
python -m repo_context.cli eval --repo examples/toy_repo --dataset experiments/toy_queries.jsonl --method structure --top-k 5
```

Reports Recall@k and MRR against gold relevant files/symbols.

## Methods

Implemented methods:

1. `random`: random chunk ranking.
2. `path`: file path / symbol name lexical matching.
3. `bm25`: pure lexical retrieval over chunk text.
4. `structure`: RepoContext's structure-aware hybrid retrieval.

The structure-aware score combines:

- BM25 text relevance
- path and symbol-name matching
- chunk-type prior: class/function/import chunks are prioritized over anonymous blocks
- dependency hint: import/call/name overlaps between query and symbol metadata
- local context compactness: shorter symbol-level chunks are mildly preferred over huge files

## Repository Layout

```text
repo_context/
  scanner.py      # repository file discovery
  chunker.py      # Python code chunking into functions/classes/imports/file chunks
  index.py        # builds searchable chunk index
  retrievers.py   # random/path/BM25/structure-aware retrievers
  metrics.py      # Recall@k, MRR
  cli.py          # command-line interface
examples/toy_repo/
  app.py
  auth.py
  db.py
  utils.py
experiments/
  toy_queries.jsonl
  run_mvp.sh
```

## Install

Python 3.10+ recommended.

```bash
pip install -e .
```

No heavy dependency is required for the MVP. The parser uses Python's built-in `ast` module for Python repositories. Tree-sitter support can be added later for multi-language parsing.

## Quick Start

```bash
pip install -e .
python -m repo_context.cli retrieve --repo examples/toy_repo --query "How does login verify password?" --method structure --top-k 5
python -m repo_context.cli eval --repo examples/toy_repo --dataset experiments/toy_queries.jsonl --method bm25 --top-k 3
python -m repo_context.cli eval --repo examples/toy_repo --dataset experiments/toy_queries.jsonl --method structure --top-k 3
```

## Expected MVP Result Format

Create `results.md` after running experiments:

```text
Method       Recall@1   Recall@3   MRR@3
random       0.xx       0.xx       0.xx
path         0.xx       0.xx       0.xx
bm25         0.xx       0.xx       0.xx
structure    0.xx       0.xx       0.xx
```

The MVP goal is not to claim SOTA. The goal is to demonstrate a clear research loop:

1. identify a real agent bottleneck: repository context retrieval;
2. implement baselines;
3. propose a structure-aware retrieval method;
4. evaluate with reproducible metrics;
5. document limitations and next steps.

## Resume Description Draft

> RepoContext: Designed and implemented a structure-aware code context retrieval method for AI programming agents. Built a Python MVP that indexes repository files into function/class-level chunks, compares random/path/BM25 baselines with a hybrid structural retriever, and evaluates retrieval quality using Recall@k and MRR on repository-level coding queries.

## Limitations

- Current parser focuses on Python via `ast`.
- The toy dataset is small and should be extended with real open-source repositories.
- Current method is retrieval-only and does not perform patch generation.
- Structural signals are heuristic; future work can add call graph construction, Tree-sitter multi-language parsing, embedding retrieval, and agent-in-the-loop evaluation.
