# RepoContext

**Structure-Aware Code Context Retrieval for AI Programming Agents**

RepoContext studies repository-level code context retrieval: given a natural-language software task and the repository state before the fix, retrieve the files and code symbols that are actually relevant to the change.

AI programming agents rarely need an entire repository at once. They need a small, useful working set: the implementation file that owns the behavior, the method that should change, and enough structural context to understand how that code participates in the repository. RepoContext is a retrieval layer for that problem. It is not a complete issue-solving agent and does not generate patches.

The project contains three connected research contributions:

1. **RepoContext-Eval v1**, a frozen evaluation dataset derived from SWE-bench Verified tasks at exact pre-fix commits.
2. **RepoContext-v1**, a two-stage retriever that combines lexical and dense retrieval with bounded repository-structure propagation and role-aware reranking.
3. **A locked evaluation campaign**, including classical baselines, dense and hybrid baselines, Dev30 method selection and ablation, and a one-shot Test90 evaluation with paired statistical analysis.

The public repository also retains the original lightweight MVP: Python repository scanning, AST-based chunking, classical retrievers, a toy repository, and a command-line interface. This makes it possible to inspect the basic retrieval pipeline without downloading model weights or real repository snapshots.

## 1. Key Results

The official locked Test90 evaluation contains 90 tasks from nine repositories that are disjoint from the three Dev30 repositories. RepoContext-v1 improves every reported aggregate file metric over the frozen Hybrid baseline.

| Method | File Hit@5 | File Recall@5 | File MRR@5 |
|---|---:|---:|---:|
| BM25 | 0.5111 | 0.4631 | 0.4044 |
| Dense CodeRankEmbed | 0.4222 | 0.3918 | 0.2537 |
| Hybrid RRF | 0.5667 | 0.5187 | 0.4165 |
| **RepoContext-v1** | **0.7889** | **0.7205** | **0.6335** |

![Locked Test90 main results](assets/fig2_test90_main_results.png)

*Locked repo-disjoint Test90 performance. RepoContext-v1 improves all six aggregate primary metrics over Hybrid RRF; four remain significant after Holm correction.*

Relative to Hybrid, RepoContext-v1 gains **+0.2170 File MRR@5**, or **+52.1% relative**. The paired 95% bootstrap confidence interval is `[0.1509, 0.2865]`, and the Holm-corrected randomization-test p-value is `0.000050`.

File Hit@5 improves from `56.7%` to `78.9%` (**+22.2 percentage points**), while File Recall@5 improves from `51.9%` to `72.1%` (**+20.2 percentage points**).

Symbol metrics use only tasks whose symbol Gold is marked `complete`; the locked Test90 denominator is 66 tasks. On this subset, RepoContext-v1 reaches `0.4848` Symbol Hit@5, `0.4245` Symbol Recall@5, and `0.3306` Symbol MRR@5. The Symbol MRR@5 improvement over Hybrid is `+0.0687`, with a paired 95% bootstrap interval of `[0.0182, 0.1250]` and a Holm-corrected p-value of `0.044910`.

These are frozen Test90 results, not Dev-selected values. The official artifacts are in [data/phase8b](data/phase8b), and the final statistical evidence is in [data/phase8c](data/phase8c).

## 2. Motivation

Repository-level retrieval is harder than searching for a literal identifier. Issue text often describes behavior rather than implementation. The relevant method may not repeat the wording of the issue, a visible failure may originate in a caller or owner class, and tests can dominate lexical results despite not being the intended implementation target. Repository scale also creates many plausible but irrelevant matches.

This produces three recurring retrieval needs:

- **Lexical and semantic matching** to connect issue language with code.
- **Structural reasoning** to move from a relevant seed to related implementation symbols.
- **Role awareness** to distinguish implementation code from tests, examples, and other supporting material.

RepoContext treats retrieval as a ranked candidate problem over structured code chunks. File localization and symbol localization remain distinct: file Gold evaluates whether the correct implementation files are found, while symbol Gold evaluates only reliable function, method, or class annotations. File or import pseudo-symbols are not used to make symbol metrics artificially easier.

## 3. Method

RepoContext-v1 is a frozen two-stage method.

```mermaid
flowchart LR
    Q[Issue or task query] --> B[BM25]
    Q --> D[CodeRankEmbed]
    B --> R[Hybrid reciprocal-rank fusion]
    D --> R
    R --> S[Top-20 relevance seeds]
    S --> P[Bounded one-hop structure propagation]
    P --> A[Role-aware reranking]
    A --> O[Ranked code context]
```

![RepoContext-v1 method overview](assets/fig1_method_overview.png)

*RepoContext-v1 architecture. Frozen Hybrid relevance seeds are followed by bounded one-hop structural propagation and role-aware reranking.*

**Stage 1: hybrid relevance retrieval.** BM25 and `nomic-ai/CodeRankEmbed` independently rank the same candidate universe. Reciprocal-rank fusion combines their rankings with `rrf_k = 60` and a fusion depth of 100. Candidate embeddings are cached by the exact candidate fingerprint, model revision, representation, and truncation policy.

**Stage 2: bounded structural and role reranking.** The top `K_seed = 20` hybrid candidates become relevance seeds. RepoContext-v1 performs conservative one-hop propagation over five frozen relation types: `call`, `reverse_call`, `import_module`, `same_owner`, and `same_file`. The structural score is normalized by a fixed denominator of five. A separate role score favors implementation-like candidates over likely tests and examples. The final frozen weights are `lambda_struct = 0.5` and `lambda_role = 0.2`.

The graph is deliberately limited. It is a static, Python-oriented structural graph derived from repository chunks and source syntax, not a complete interprocedural call graph or a dynamic dependency graph. This bounded design keeps propagation interpretable and avoids turning a single noisy seed into repository-wide expansion.

The final implementation is in [repo_context/repocontext_v1.py](repo_context/repocontext_v1.py), with structural graph construction in [repo_context/structure_graph.py](repo_context/structure_graph.py). The exact frozen configuration and fingerprint are recorded in [data/phase7c4/repocontext_v1_final_manifest.json](data/phase7c4/repocontext_v1_final_manifest.json).

## 4. From RepoContext-v0 to RepoContext-v1

The original structure-aware retriever, now described as RepoContext-v0, directly combined lexical relevance with path, symbol, light dependency, chunk-type, and compactness features. It was useful as an MVP and remains available through the CLI as `structure`. On Dev30, however, v0 was not consistently better than the stronger Hybrid baseline.

The frozen failure analysis identified several hypotheses: heterogeneous signals were entangled in one score; candidate-to-candidate structural propagation was absent; test and implementation roles could be confused; feature scales could interact poorly; and indirect localization cases needed a way to move from a strong seed to its structural neighbor. These observations motivated v1's staged design.

The distinction matters for reproducibility. The v1 design, relation set, tuning grid, and selection rule were frozen before v1 Test90 performance was observed. RepoContext-v1 is not a renamed v0 score, and the `structure` CLI smoke test below should not be interpreted as an execution of the final v1 method.

## 5. RepoContext-Eval v1

RepoContext-Eval v1 contains **120 SWE-bench Verified-derived software tasks from 12 Python repositories**. It is split into **Dev30** and **Test90** with repository-disjoint assignment:

- Dev30: 30 tasks from `psf/requests`, `pydata/xarray`, and `pylint-dev/pylint`.
- Test90: 90 tasks from nine different repositories.

Every retrieval corpus is built from the task's exact `base_commit`, representing the repository before the fix. Queries preserve issue provenance and are formed only from information available before the patch, such as issue title and issue body. Gold patches and fixed code are used to derive evaluation labels, never to form the retrieval query.

The schema separates:

- `gold_edit_files`: implementation files that exist in the base repository and are retrieval targets.
- `gold_test_files`: changed tests, retained separately from implementation Gold.
- `gold_edit_symbols`: reliable base-side `function`, `method`, or `class` locations.
- `changed_files` and patch metadata: provenance for the full patch, including unsupported or non-target files.

Symbol Gold has three completeness states. `complete` means every implementation edit has reliable base-side symbol Gold; `partial` means at least one reliable symbol exists but another implementation edit has no formal symbol annotation; `unavailable` means no reliable function, method, or class Gold is available. This status prevents module-level edits, new symbols, or unresolved mappings from being represented as file pseudo-symbols.

The frozen dataset artifacts and integrity manifest are in [data/dataset_v1/final](data/dataset_v1/final). Dataset construction uses patch old-side line information and the pre-fix AST, including separate handling for modifications, deletions, insertion boundaries, added files, and new symbols.

## 6. Evaluation Protocol

The evaluation protocol was frozen before Test90 results were observed.

- All methods rank the same candidate chunks for each task.
- Candidate fingerprints verify fairness across methods and cached dense embeddings.
- The repository state is the exact task `base_commit`.
- File metrics use implementation file Gold.
- Symbol metrics report a complete-only primary view; partial and unavailable tasks are excluded from that denominator.
- Dev30 is used for method selection and ablation.
- Test90 is used once for final locked evaluation.
- No Test90 result is used for tuning, relation selection, or method revision.

The official suite includes Random, Path/Symbol, BM25, Dense CodeRankEmbed, Hybrid RRF, RepoContext-v0, and RepoContext-v1. Metrics are Hit@1/3/5, Recall@1/3/5, and MRR@5 at both file and eligible symbol levels.

The one-shot runner used atomic publication: partial progress did not expose aggregate performance, and official artifacts were published only after all 90 tasks and reproducibility checks completed. This separates execution recovery from test-time model selection.

## 7. Main Test90 Results

The complete locked file-level table is:

| Method | Hit@1 | Hit@3 | Hit@5 | Recall@1 | Recall@3 | Recall@5 | MRR@5 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Random | 0.0111 | 0.0222 | 0.0333 | 0.0037 | 0.0042 | 0.0190 | 0.0194 |
| Path/Symbol | 0.2556 | 0.3778 | 0.4444 | 0.2181 | 0.3431 | 0.4042 | 0.3285 |
| BM25 | 0.3333 | 0.4667 | 0.5111 | 0.2968 | 0.4181 | 0.4631 | 0.4044 |
| Dense CodeRankEmbed | 0.1667 | 0.3222 | 0.4222 | 0.1487 | 0.2992 | 0.3918 | 0.2537 |
| Hybrid RRF | 0.3444 | 0.4889 | 0.5667 | 0.3079 | 0.4492 | 0.5187 | 0.4165 |
| RepoContext-v0 | 0.3222 | 0.4556 | 0.5667 | 0.2954 | 0.4052 | 0.5153 | 0.4052 |
| **RepoContext-v1** | **0.5556** | **0.6889** | **0.7889** | **0.5061** | **0.6224** | **0.7205** | **0.6335** |

On the 66 complete-symbol tasks, the compact symbol-level results are:

| Method | Symbol Hit@5 | Symbol Recall@5 | Symbol MRR@5 |
|---|---:|---:|---:|
| Random | 0.0000 | 0.0000 | 0.0000 |
| Path/Symbol | 0.2727 | 0.2260 | 0.1735 |
| BM25 | 0.3182 | 0.2743 | 0.2235 |
| Dense CodeRankEmbed | 0.2424 | 0.2148 | 0.1659 |
| Hybrid RRF | 0.4091 | 0.3604 | 0.2619 |
| RepoContext-v0 | 0.3333 | 0.2977 | 0.2205 |
| **RepoContext-v1** | **0.4848** | **0.4245** | **0.3306** |

These tables are descriptive summaries of the frozen artifacts. They are not regenerated estimates and do not imply end-to-end patch success.

See the full experimental analysis in [results.md](results.md).

## 8. Dev30 Ablation

**DEV30 ONLY.** All ablations use the selected parameters `K_seed = 20`, `lambda_struct = 0.5`, and `lambda_role = 0.2`; no ablation variant was retuned.

| Variant | File MRR@5 | Symbol MRR@5 |
|---|---:|---:|
| Hybrid | 0.5772 | 0.4000 |
| Hybrid + Role | 0.6567 | 0.4421 |
| Hybrid + Structure | 0.6217 | 0.4476 |
| Full RepoContext-v1 | 0.7161 | 0.4841 |

Relation ablations use the frozen convention `Contribution(r) = Metric(V1) - Metric(V1-r)`. Positive values mean performance fell when the relation was removed; negative values mean the removal improved the metric.

| Removed relation | File MRR contribution | Symbol MRR contribution |
|---|---:|---:|
| `call` | +0.0289 | +0.0262 |
| `reverse_call` | +0.0161 | +0.0357 |
| `import_module` | 0.0000 | 0.0000 |
| `same_owner` | +0.0167 | +0.0024 |
| `same_file` | -0.0028 | +0.0024 |

These are Dev30 descriptive ablations, not causal estimates. They were not used to revise the frozen Test90 method after selection.

## 9. Robustness and Statistical Evidence

RepoContext-v1's Test90 gain is not confined to a single aggregate. Against Hybrid, repository-level File MRR improves in eight of nine Test repositories, ties in one, and worsens in none. File Hit@5 improves in six repositories and ties in three. Two repositories have very small task counts (`seaborn`, n=2; `flask`, n=1), so repository slices are descriptive rather than inferential.

Across all six frozen difficulty slices, File MRR gains are positive: `explicit_file=true/false`, `explicit_symbol=true/false`, and `multi_file=true/false`. Gains remain substantial on tasks without an explicit file or symbol mention in the query. Rank-change analysis records 37 tasks improved, 52 unchanged, and one worsened. Twenty Hybrid misses at rank 5 become RepoContext-v1 hits; there are no reverse hit-to-miss transitions.

Paired task-level statistical analysis reports all six primary deltas as numerically positive. After Holm correction, File Hit@5, File Recall@5, File MRR@5, and complete-only Symbol MRR@5 are significant at 0.05. Complete-only Symbol Hit@5 and Symbol Recall@5 remain positive but are not significant (`p = 0.092499` for each). Confidence intervals, paired randomization tests, bootstrap settings, and multiplicity correction are frozen in [data/phase8c](data/phase8c).

## 10. Quick Start

Install the local package:

```bash
python -m pip install -e .
```

Run the lightweight toy retrieval example:

```bash
python -m repo_context.cli retrieve --repo examples/toy_repo --query "How does login verify password?" --method structure --top-k 5
```

This command exercises the scanner, Python AST chunker, index, and legacy RepoContext-v0 structure-aware retriever. It does **not** reproduce the final RepoContext-v1 results. The final method requires the pinned CodeRankEmbed model, exact repository checkouts, frozen dataset, candidate fingerprints, and dense embedding caches; its implementation and locked runners are retained for research reproducibility rather than presented as a one-command lightweight demo.

## 11. Repository Structure

```text
repo_context/
  scanner.py                 repository file discovery
  chunker.py                 Python AST-based structured chunks
  index.py                   candidate index construction
  retrievers.py              classical and legacy retrievers
  dense.py                   CodeRankEmbed backend and cache handling
  hybrid.py                  reciprocal-rank fusion
  structure_graph.py         bounded structural graph
  repocontext_v1.py          final RepoContext-v1 scorer
  dataset/                   schema, patch Gold, repository preparation
  evaluation/                frozen evaluation and analysis modules
scripts/                     validation and frozen campaign entry points
data/
  dataset_v1/final/          RepoContext-Eval v1 artifacts
  phase7c4/                  final method freeze
  phase8b/                   official locked Test90 results
  phase8c/                   final statistical evidence
tests/                       offline regression and protocol tests
examples/toy_repo/           small runnable repository
experiments/                 toy queries and baseline manifests
```

## 12. Reproducibility

The final method fingerprint is:

```text
848a40d4cb1f89a97e4f176245fc39f32c7955ee8ad56e35b5961422035f34b8
```

Important Git checkpoints are:

- `repocontext-v1-final`: final method semantics.
- `phase8a-gpu-ready`: exact Test90 dense cache readiness evidence.
- `phase8b-runner-ready`: locked one-shot evaluation runner.
- `phase8b-test90-final`: official Test90 result freeze.
- `repocontext-final-evidence`: final statistical evidence.

Validate the local frozen artifacts with:

```bash
python -m pytest -q
python scripts/validate_dataset_v1.py --final-dir data/dataset_v1/final --dataset-root data/dataset_v1 --cache-dir data/cache/repos
python scripts/validate_baselines_v1.py
```

The Dataset validator requires exact base repositories in `data/cache/repos`. Dense evaluation additionally requires model weights and embedding caches, which are intentionally not stored in Git. Final statistics can be rebuilt from the already frozen Test90 results without rerunning retrieval:

```bash
python scripts/build_phase8c_analysis.py
```

See [data/release/repo_context_v1_release_notes.md](data/release/repo_context_v1_release_notes.md) for the release-level provenance summary.

## 13. Limitations

1. RepoContext evaluates retrieval, not end-to-end patch generation or issue resolution.
2. Structural propagation is conservative, static, and one hop; it is not a complete call or dependency graph.
3. The dataset and symbol extraction pipeline are Python-focused.
4. Dev30 is intentionally small and covers only three repositories.
5. The selected `K_seed = 20` lies at the upper boundary of the frozen Dev grid, so larger seed sets were not studied.
6. The structurally dense `import_module` relation was neutral in the Dev top-5 aggregate ablation; relation utility may vary by repository and query.
7. Complete symbol Gold covers 21 of 30 Dev tasks and 66 of 90 Test tasks, so symbol metrics use a smaller denominator.
8. The current evaluation ranks chunks at fixed `k`; token-budget-aware context packing is not evaluated.

The reported gains support a narrow conclusion: on this frozen Python repository retrieval benchmark, bounded structural propagation and role-aware reranking improve the selected Hybrid candidate ranking. They do not establish that RepoContext always improves an autonomous coding agent, that every structural relation is universally useful, or that repository slices with very small sample sizes generalize independently.

The project keeps Dev selection, Test evaluation, and post-test statistical analysis separate so that negative or mixed future findings can be reported without redefining the frozen method.

## 14. Project Status

- Research experiments: complete.
- RepoContext-v1: frozen.
- Final Test90 evaluation: complete.
- Statistical analysis: complete.
- Current phase: research communication and release.

RepoContext-v1, RepoContext-Eval v1, the Test90 results, and the final statistical analysis are frozen. The repository is in research-release preparation. No Test90-driven method revision, hidden second test run, or RepoContext-v2 result is part of this release.

Future work may study broader languages, stronger repository graphs, learned role modeling, and token-budget-aware packing, but those are outside the frozen v1 evidence.

## 15. Citation

RepoContext is currently released as a research repository. A formal paper citation is not yet available. Until then, cite the repository and identify the frozen evidence version:

```text
RepoContext: Structure-Aware Code Context Retrieval for AI Programming Agents.
RepoContext-v1 method and RepoContext-Eval v1 dataset,
tag: repocontext-final-evidence.
```

Please do not invent publication metadata, author lists, venues, or benchmark claims beyond the frozen artifacts in this repository.
