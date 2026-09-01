# RepoContext-v1 — Final Research Release

## Release Overview

This release freezes the first complete RepoContext research campaign: RepoContext-Eval v1, the RepoContext-v1 retrieval method, the official locked Test90 evaluation, and the final paired statistical analysis.

RepoContext addresses repository-level code context retrieval for AI programming agents. Given a natural-language software task and the repository state before its fix, the retriever ranks relevant implementation files and structured Python symbols. The project evaluates retrieval quality only; it does not claim end-to-end issue resolution or patch-generation performance.

The release preserves the complete experimental progression. Classical baselines, dense retrieval, Hybrid reciprocal-rank fusion, the original RepoContext-v0 structure-aware retriever, and the final RepoContext-v1 method all use the same per-task candidate universe. Candidate fingerprints and exact base commits protect cross-method fairness.

## Final Method

RepoContext-v1 is a frozen two-stage reranker.

1. **Hybrid relevance retrieval.** BM25 and `nomic-ai/CodeRankEmbed` rank the same structured chunk candidates. Reciprocal-rank fusion combines both lists using `rrf_k = 60` and a fusion depth of 100.
2. **Structure and role reranking.** The top 20 Hybrid candidates become relevance seeds. A bounded one-hop graph propagates evidence through `call`, `reverse_call`, `import_module`, `same_owner`, and `same_file` relations. A separate role score distinguishes likely implementation code from tests and examples.

The final weights are `lambda_struct = 0.5` and `lambda_role = 0.2`. The relation set, graph semantics, parameter grid, and deterministic selection rule were fixed on Dev30 before Test90 performance was observed. The final method fingerprint is:

```text
848a40d4cb1f89a97e4f176245fc39f32c7955ee8ad56e35b5961422035f34b8
```

The graph is intentionally conservative. It is not a full interprocedural call graph, dynamic dependency graph, or learned graph neural retriever.

## RepoContext-Eval v1

RepoContext-Eval v1 contains 120 SWE-bench Verified-derived tasks from 12 Python repositories. Every task records an exact `base_commit`, and every retrieval corpus corresponds to that pre-fix repository state.

The frozen split is repository-disjoint:

- **Dev30:** 30 tasks from three repositories, used for method selection and ablation.
- **Test90:** 90 tasks from nine different repositories, used once for final evaluation.

Queries preserve pre-fix issue provenance. Patch content, fixed code, implementation details, Gold files, and Gold symbols are not used to construct queries.

Gold annotations distinguish implementation files, test files, and base-side functions, methods, or classes. Symbol Gold is labeled `complete`, `partial`, or `unavailable`; official complete-only symbol metrics therefore use 21 Dev tasks and 66 Test tasks. Module-level and import-only edits retain file Gold without creating file pseudo-symbols.

## Official Locked Test90 Results

The official evaluation completed all 90 tasks with seven frozen methods and no skipped task. Dense cache validation was 90/90 exact, candidate fingerprint mismatches were zero, and results were atomically published only after the complete campaign.

| Method | File Hit@5 | File Recall@5 | File MRR@5 |
|---|---:|---:|---:|
| Random | 0.0333 | 0.0190 | 0.0194 |
| Path/Symbol | 0.4444 | 0.4042 | 0.3285 |
| BM25 | 0.5111 | 0.4631 | 0.4044 |
| Dense CodeRankEmbed | 0.4222 | 0.3918 | 0.2537 |
| Hybrid RRF | 0.5667 | 0.5187 | 0.4165 |
| RepoContext-v0 | 0.5667 | 0.5153 | 0.4052 |
| **RepoContext-v1** | **0.7889** | **0.7205** | **0.6335** |

On the 66 complete-symbol Test tasks, RepoContext-v1 records `0.4848` Symbol Hit@5, `0.4245` Symbol Recall@5, and `0.3306` Symbol MRR@5. Hybrid records `0.4091`, `0.3604`, and `0.2619`, respectively.

Relative to Hybrid, RepoContext-v1 improves File MRR@5 by `+0.2170`, a `+52.1%` relative increase. Rank-change analysis finds 37 improved tasks, 52 unchanged tasks, and one worsened task. Twenty Hybrid misses at rank 5 become RepoContext-v1 hits, with no reverse hit-to-miss transition.

## Statistical Evidence

Final Phase 8C analysis uses paired task-level comparisons, bootstrap confidence intervals, randomization tests, and Holm correction across the six primary Hybrid-versus-v1 hypotheses.

- File MRR@5: delta `+0.2170`, 95% CI `[0.1509, 0.2865]`, corrected `p = 0.000050`.
- File Hit@5: delta `+0.2222`, corrected `p = 0.000011`.
- File Recall@5: delta `+0.2019`, 95% CI `[0.1259, 0.2833]`, corrected `p = 0.000050`.
- Complete-only Symbol MRR@5: delta `+0.0687`, 95% CI `[0.0182, 0.1250]`, corrected `p = 0.044910`.
- Complete-only Symbol Hit@5 and Recall@5 are positive but not significant after correction (`p = 0.092499` each).

Repository and difficulty slices are descriptive. File MRR improves in eight Test repositories and ties in one; no repository slice worsens. Some repository slices are very small, including Seaborn with two tasks and Flask with one, so no independent generalization claim is made for those slices.

## Methodological Freeze

This release maintains a strict chronology:

- Method semantics were frozen before final Test evaluation.
- Dev30 selected one configuration from a predetermined eight-configuration grid.
- Relation ablations used fixed selected parameters and did not retune variants.
- Test90 was run as one locked campaign after a 90/90 dense-cache readiness gate.
- Test90 results were not used to revise weights, relation membership, graph semantics, the dataset, or Gold annotations.
- Phase 8C consumed frozen Test90 artifacts and did not rerun retrieval.

The release does not contain a Test-selected RepoContext-v1.1 or RepoContext-v2. Dev ablation observations, including the neutral `import_module` top-5 contribution and mixed `same_file` contribution, were not used to alter the official Test method.

## Reproducibility Identifiers

The following Git tags identify the principal frozen stages:

- `repocontext-v1-final`: final method semantics.
- `phase8a-gpu-ready`: exact Test90 dense-cache readiness evidence.
- `phase8b-runner-ready`: locked Test90 evaluation runner.
- `phase8b-test90-final`: official Test90 result artifacts.
- `repocontext-final-evidence`: final statistical analysis and evidence.

Core artifacts:

- Dataset: [data/dataset_v1/final](../dataset_v1/final)
- Method manifest: [data/phase7c4/repocontext_v1_final_manifest.json](../phase7c4/repocontext_v1_final_manifest.json)
- Official Test90 results: [data/phase8b](../phase8b)
- Final statistical evidence: [data/phase8c](../phase8c)

Model weights, repository caches, and dense embedding arrays are intentionally excluded from Git. Their metadata, model revision, candidate fingerprints, dimensions, normalization checks, and readiness evidence remain in the frozen campaign artifacts.

## Limitations

- Retrieval quality is not equivalent to end-to-end agent success.
- The structural graph is static, Python-oriented, bounded, and one hop.
- Dev30 is small and covers three repositories.
- Complete symbol Gold covers only a subset of tasks.
- The chosen top-20 seed count is at the upper boundary of the frozen Dev grid.
- No token-budget-aware context packing is evaluated.
- Repository slices with very small sample sizes should be interpreted cautiously.
- Results apply to the frozen RepoContext-Eval v1 protocol and should not be generalized to all repositories or programming languages without further study.

## Release Status

RepoContext-v1, RepoContext-Eval v1, official Test90 results, and final statistical evidence are complete and frozen. This document records the final v1 research evidence; it does not announce or imply a subsequent method revision.
