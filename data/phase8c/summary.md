# Phase 8C Locked Statistical Analysis

- Source Phase 8B manifest SHA-256: `cd8f1d0c560e8d5f8eeee16843910d3a9fbe1dc02992b24673bd014ed9de1ac6`
- Retrieval rerun: false
- Test ranking regenerated: false
- Test results used for tuning: false

## Primary Comparisons

| Scope | Metric | Hybrid | RepoContext-v1 | Delta | 95% CI | Raw p | Holm p | Significant |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | --- |
| file | FileMRR@5 | 0.416481 | 0.633519 | 0.217037 | [0.150926, 0.286486] | 9.9999e-06 | 4.99995e-05 | yes |
| file | FileHit@5 | 0.566667 | 0.788889 | 0.222222 | n/a | 1.90735e-06 | 1.14441e-05 | yes |
| file | FileRecall@5 | 0.518651 | 0.720503 | 0.201852 | [0.125926, 0.283333] | 9.9999e-06 | 4.99995e-05 | yes |
| symbol_complete | SymbolMRR@5 | 0.261869 | 0.330556 | 0.068687 | [0.018182, 0.125000] | 0.0149699 | 0.0449096 | yes |
| symbol_complete | SymbolHit@5 | 0.409091 | 0.484848 | 0.075758 | n/a | 0.0625 | 0.0924991 | no |
| symbol_complete | SymbolRecall@5 | 0.360390 | 0.424468 | 0.064078 | [0.011048, 0.129735] | 0.0462495 | 0.0924991 | no |

## Case Study Set

- A_all_file_rank_regressions: 1
- B_all_complete_symbol_rank_regressions: 3
- C_top5_file_rank_improvements: 5
- D_up_to5_hybrid_miss5_to_v1_hit5: 5
- E_up_to5_persistent_both_miss5: 5

Status: **final_statistical_analysis_complete**
