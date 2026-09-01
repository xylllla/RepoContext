# RepoContext-v1 Experimental Results

## 1. Results Overview

This page records the final frozen evidence for RepoContext-v1. It is a communication layer over the committed Phase 7 and Phase 8 artifacts, not a new evaluation. No retriever was rerun, no ranking was regenerated, and no Test90 result was used to revise the method.

The locked Test90 contains 90 tasks from nine repositories that are repository-disjoint from Dev30. RepoContext-v1 raises File MRR@5 from `0.4165` for Hybrid RRF to `0.6335`, an absolute gain of `+0.2170` and a relative gain of `+52.1%`. File Hit@5 rises from `0.5667` to `0.7889`, and File Recall@5 rises from `0.5187` to `0.7205`. The primary complete-symbol denominator is 66 tasks.

All six primary aggregate metrics improve numerically. After Holm correction across the six frozen hypotheses, File MRR@5, File Hit@5, File Recall@5, and complete-symbol MRR@5 are significant at `alpha = 0.05`. Complete-symbol Hit@5 and Recall@5 are positive but not significant after correction.

![RepoContext-v1 method overview](assets/fig1_method_overview.png)

*Figure 1. RepoContext-v1 architecture. A frozen Hybrid retriever identifies relevance seeds, followed by bounded one-hop structural propagation over conservative repository relations and role-aware reranking.*

The architecture has two frozen stages. BM25 and CodeRankEmbed are combined with reciprocal-rank fusion. The top 20 Hybrid candidates seed a conservative, one-hop graph over `call`, `reverse_call`, `import_module`, `same_owner`, and `same_file` relations. Structural and role scores are then applied with `lambda_struct = 0.5` and `lambda_role = 0.2`. This is not a complete call graph or dynamic dependency graph.

## 2. Locked Test90 Main Results

![Locked Test90 main results](assets/fig2_test90_main_results.png)

*Figure 2. Locked repo-disjoint Test90 performance. RepoContext-v1 improves all six aggregate primary metrics over Hybrid RRF. Four metrics remain significant after Holm correction.*

The official seven-method file-level table uses one shared candidate universe for every task. Candidate fingerprints were audited before evaluation, and the result campaign completed all 90 tasks without skips.

| Method | Hit@1 | Hit@3 | Hit@5 | Recall@1 | Recall@3 | Recall@5 | MRR@5 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Random | 0.0111 | 0.0222 | 0.0333 | 0.0037 | 0.0042 | 0.0190 | 0.0194 |
| Path/Symbol | 0.2556 | 0.3778 | 0.4444 | 0.2181 | 0.3431 | 0.4042 | 0.3285 |
| BM25 | 0.3333 | 0.4667 | 0.5111 | 0.2968 | 0.4181 | 0.4631 | 0.4044 |
| Dense CodeRankEmbed | 0.1667 | 0.3222 | 0.4222 | 0.1487 | 0.2992 | 0.3918 | 0.2537 |
| Hybrid RRF | 0.3444 | 0.4889 | 0.5667 | 0.3079 | 0.4492 | 0.5187 | 0.4165 |
| RepoContext-v0 | 0.3222 | 0.4556 | 0.5667 | 0.2954 | 0.4052 | 0.5153 | 0.4052 |
| **RepoContext-v1** | **0.5556** | **0.6889** | **0.7889** | **0.5061** | **0.6224** | **0.7205** | **0.6335** |

RepoContext-v1 has the highest value in every displayed file metric. This is a retrieval result: it measures localization of frozen implementation Gold and does not measure patch generation or end-to-end SWE-bench resolution.

## 3. Complete-Symbol Results

The primary symbol aggregate includes only tasks with `symbol_gold_status = complete`. Partial and unavailable symbol cases are excluded rather than represented with file or import pseudo-symbols. The resulting Test90 denominator is 66.

| Method | Symbol Hit@5 | Symbol Recall@5 | Symbol MRR@5 |
|---|---:|---:|---:|
| Random | 0.0000 | 0.0000 | 0.0000 |
| Path/Symbol | 0.2727 | 0.2260 | 0.1735 |
| BM25 | 0.3182 | 0.2743 | 0.2235 |
| Dense CodeRankEmbed | 0.2424 | 0.2148 | 0.1659 |
| Hybrid RRF | 0.4091 | 0.3604 | 0.2619 |
| RepoContext-v0 | 0.3333 | 0.2977 | 0.2205 |
| **RepoContext-v1** | **0.4848** | **0.4245** | **0.3306** |

Relative to Hybrid, the complete-symbol deltas are `+0.0758` Hit@5, `+0.0641` Recall@5, and `+0.0687` MRR@5. Only the MRR improvement remains significant after the frozen multiple-comparison correction.

## 4. Statistical Evidence

Phase 8C applies paired task-level tests to Hybrid RRF versus RepoContext-v1. MRR and Recall use paired sign-flip randomization tests; Hit uses exact paired McNemar tests. Four continuous metrics also have paired bootstrap intervals. Holm-Bonferroni correction is applied jointly to six primary hypotheses.

| Metric | Hybrid | RepoContext-v1 | Delta | 95% CI | Raw p | Holm p | Significant? |
|---|---:|---:|---:|---:|---:|---:|:---:|
| File MRR@5 | 0.4165 | 0.6335 | +0.2170 | [0.1509, 0.2865] | 0.000010 | 0.000050 | Yes |
| File Hit@5 | 0.5667 | 0.7889 | +0.2222 | not reported | 0.00000191 | 0.000011 | Yes |
| File Recall@5 | 0.5187 | 0.7205 | +0.2019 | [0.1259, 0.2833] | 0.000010 | 0.000050 | Yes |
| Symbol MRR@5 | 0.2619 | 0.3306 | +0.0687 | [0.0182, 0.1250] | 0.014970 | 0.044910 | Yes |
| Symbol Hit@5 | 0.4091 | 0.4848 | +0.0758 | not reported | 0.062500 | 0.092499 | No |
| Symbol Recall@5 | 0.3604 | 0.4245 | +0.0641 | [0.0110, 0.1297] | 0.046250 | 0.092499 | No |

The bootstrap interval is a per-metric uncertainty summary; the final significance decision uses the Holm-adjusted p-value across all six hypotheses. This distinction matters for Symbol Recall@5: its frozen bootstrap interval excludes zero, but it is not significant after the family-wise correction. No confidence interval was part of the frozen protocol for either Hit@5 metric, so none is invented here.

## 5. Dev30 Ablation

**DEV30 ONLY.** These are descriptive, fixed-parameter ablations using the selected `K_seed = 20`, `lambda_struct = 0.5`, and `lambda_role = 0.2`. Variants were not independently retuned.

| Variant | File MRR@5 | Symbol MRR@5 |
|---|---:|---:|
| Hybrid | 0.5772 | 0.4000 |
| Hybrid + Role | 0.6567 | 0.4421 |
| Hybrid + Structure | 0.6217 | 0.4476 |
| Full RepoContext-v1 | 0.7161 | 0.4841 |

Relation contribution is defined as `Metric(V1) - Metric(V1 without relation r)`. Positive values mean the full method scored higher than the corresponding removal variant.

| Removed relation | File MRR contribution | Symbol MRR contribution |
|---|---:|---:|
| `call` | +0.0289 | +0.0262 |
| `reverse_call` | +0.0161 | +0.0357 |
| `import_module` | 0.0000 | 0.0000 |
| `same_owner` | +0.0167 | +0.0024 |
| `same_file` | -0.0028 | +0.0024 |

Because role gating and structural support interact, these deltas are not an additive decomposition and do not establish independent causal effects. They describe behavior on Dev30 only and were not used to revise the frozen Test90 method.

## 6. Dev-to-Test Effect Persistence

![Dev-to-Test effect persistence](assets/fig3_dev_test_generalization.png)

*Figure 3. Dev-to-Test effect persistence. Positive V1-over-Hybrid deltas observed during Dev selection remain positive on repo-disjoint Test90. Dev and Test are reported separately and are not pooled.*

All six V1-minus-Hybrid deltas are positive on both splits. File-level Test90 deltas are larger than their Dev30 counterparts, while the three symbol deltas remain positive but are smaller on Test90. This is descriptive evidence of sign persistence, not a test that Test effects are statistically better than Dev effects. No Dev-versus-Test significance test was performed.

## 7. Repository-Level Robustness

![Repository-level robustness](assets/fig4_repository_robustness.png)

*Figure 4. Repository-level File MRR@5 on Test90. RepoContext-v1 improves in eight repositories and ties in one. Repository slices are descriptive only.*

File MRR@5 improves in eight of nine Test repositories and ties in `mwaskom/seaborn`. File Hit@5 improves in six and ties in three; neither metric has a repository-level regression. The largest File MRR gains appear in `pytest-dev/pytest` and `matplotlib/matplotlib`, but these comparisons are not independent hypothesis tests. Sample sizes differ substantially: Seaborn contains two tasks and Flask contains one, so their displayed values should not be interpreted as stable repository estimates.

## 8. Difficulty Slices

The six slices are frozen partitions based on whether the issue text explicitly mentions a file or symbol and whether the task has multiple implementation Gold files. No slice-level significance testing was added.

| File slice | n | H MRR | V1 MRR | H Hit | V1 Hit | H Recall | V1 Recall |
|---|---:|---:|---:|---:|---:|---:|---:|
| `explicit_file = false` | 55 | 0.3076 | 0.5748 | 0.4545 | 0.7455 | 0.4303 | 0.6970 |
| `explicit_file = true` | 35 | 0.5876 | 0.7257 | 0.7429 | 0.8571 | 0.6575 | 0.7575 |
| `explicit_symbol = false` | 46 | 0.3583 | 0.6623 | 0.5217 | 0.8043 | 0.4837 | 0.7409 |
| `explicit_symbol = true` | 44 | 0.4773 | 0.6034 | 0.6136 | 0.7727 | 0.5552 | 0.6991 |
| `multi_file = false` | 78 | 0.4053 | 0.6194 | 0.5513 | 0.7564 | 0.5513 | 0.7564 |
| `multi_file = true` | 12 | 0.4889 | 0.7250 | 0.6667 | 1.0000 | 0.3065 | 0.4871 |

File MRR, Hit, and Recall gains remain positive in all six slices. Gains remain substantial when the task text does not explicitly name a file or symbol.

| Complete-symbol slice | n | H MRR | V1 MRR | H Hit | V1 Hit | H Recall | V1 Recall |
|---|---:|---:|---:|---:|---:|---:|---:|
| `explicit_file = false` | 38 | 0.1346 | 0.2004 | 0.2632 | 0.3421 | 0.2500 | 0.3202 |
| `explicit_file = true` | 28 | 0.4345 | 0.5071 | 0.6071 | 0.6786 | 0.5102 | 0.5660 |
| `explicit_symbol = false` | 31 | 0.1301 | 0.1957 | 0.2581 | 0.3548 | 0.2258 | 0.3065 |
| `explicit_symbol = true` | 35 | 0.3786 | 0.4500 | 0.5429 | 0.6000 | 0.4796 | 0.5290 |
| `multi_file = false` | 61 | 0.2287 | 0.3030 | 0.3770 | 0.4590 | 0.3689 | 0.4372 |
| `multi_file = true` | 5 | 0.6667 | 0.6667 | 0.8000 | 0.8000 | 0.2571 | 0.2696 |

The complete-symbol multi-file slice has only five tasks and ties on MRR and Hit. These symbol slices are descriptive and use different denominators from the 90-task file slices.

## 9. Rank-Change Analysis

Best-Gold-file rank improves for 37 tasks, remains unchanged for 52, and worsens for one. Twenty tasks move from a Hybrid miss at rank 5 to a RepoContext-v1 hit at rank 5; no task makes the reverse hit-to-miss transition.

On the 66 complete-symbol tasks, best-Gold-symbol rank improves for 13, remains unchanged for 50, and worsens for three. These are best-Gold rank comparisons. They do not mean every metric improved for every task, and they do not count movements among non-Gold candidates as separate outcomes.

## 10. Representative Cases

The cases below are selected only from the frozen Phase 8C case-study artifact. `>5` means no Gold target appears in the reported top five.

| Instance | Repository | Frozen category | Hybrid best Gold | V1 best Gold | Factual note |
|---|---|---|---:|---:|---|
| `pytest-dev__pytest-10081` | pytest-dev/pytest | miss@5 to hit@5 | >5 | 1 | The Gold implementation file enters at rank 1; the Gold method remains outside the top five. |
| `matplotlib__matplotlib-22871` | matplotlib/matplotlib | top-5 file improvement | >5 | 1 | The Gold `dates.py` file enters at rank 1 through an implementation class; the edited method itself is outside the top five. |
| `astropy__astropy-13236` | astropy/astropy | file regression | 4 | 5 | The same Gold file and Gold method remain in the top five but each moves down one position. |
| `sympy__sympy-12481` | sympy/sympy | symbol regression | 1 | 1 | The Gold file stays first while the Gold method moves from symbol rank 1 to rank 2. |
| `mwaskom__seaborn-3069` | mwaskom/seaborn | persistent both-miss | >5 | >5 | Both methods miss the Gold implementation file in the top five; symbol Gold is partial. |
| `matplotlib__matplotlib-20488` | matplotlib/matplotlib | persistent both-miss | >5 | >5 | Both methods miss the Gold `image.py` file and complete Gold method in the top five. |

These records support bounded observations about ranking positions and visible top-five candidates. They do not establish why a relation helped or failed in a particular task.

## 11. Evidence Limitations

The evaluation measures retrieval, not patch correctness or agent task completion. Structural parsing is Python-focused, and the graph is static, conservative, and one hop. Dev30 contains only three repositories, while complete symbol Gold covers 21 Dev and 66 Test tasks. Repository and difficulty slices are descriptive; small slices can be unstable. The selected G8 configuration is at the upper boundary of the preregistered seed grid, `import_module` is structurally dense but neutral in the Dev top-5 aggregate ablation, and token-budget-aware context packing is outside the frozen protocol.

The Test90 results belong to this exact dataset, candidate universe, method fingerprint, and evaluation protocol. They do not establish universal superiority across languages, repository types, or end-to-end agents.

## 12. Reproducibility and Frozen Sources

The final method fingerprint is:

```text
848a40d4cb1f89a97e4f176245fc39f32c7955ee8ad56e35b5961422035f34b8
```

The principal tags are `repocontext-v1-final`, `phase8b-test90-final`, and `repocontext-final-evidence`. Figure inputs and output hashes are recorded in [data/release/figure_sources.json](data/release/figure_sources.json). The official metric source is [data/phase8b/method_summary.json](data/phase8b/method_summary.json); slices and per-task rank changes are under [data/phase8b](data/phase8b); paired statistical evidence and frozen case studies are under [data/phase8c](data/phase8c); Dev ablations are under [data/phase7c3](data/phase7c3).

Regenerate only the communication figures with:

```bash
python scripts/build_release_figures.py
```

The script reads frozen JSON and manifest files only. It does not import retrievers, construct rankings, access model weights, or read Dense caches. This Phase 9B release records `retrieval_rerun = false`, `test_ranking_regenerated = false`, `new_hypotheses_tested = false`, `method_modified = false`, `dataset_modified = false`, and `gold_modified = false`.
