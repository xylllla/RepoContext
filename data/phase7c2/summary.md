# RepoContext Phase 7C.2

## Frozen Grid

| ID | K_seed | lambda_struct | lambda_role | FileMRR@5 | FileHit@5 | FileRecall@5 | SymbolMRR@5 | SymbolHit@5 | SymbolRecall@5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| G1 | 10 | 0.25 | 0.1 | 0.665556 | 0.833333 | 0.758333 | 0.435714 | 0.666667 | 0.642857 |
| G2 | 10 | 0.25 | 0.2 | 0.680000 | 0.833333 | 0.783333 | 0.442063 | 0.666667 | 0.666667 |
| G3 | 10 | 0.5 | 0.1 | 0.683889 | 0.833333 | 0.758333 | 0.434127 | 0.666667 | 0.642857 |
| G4 | 10 | 0.5 | 0.2 | 0.702222 | 0.833333 | 0.783333 | 0.446032 | 0.666667 | 0.666667 |
| G5 | 20 | 0.25 | 0.1 | 0.658889 | 0.800000 | 0.725000 | 0.426190 | 0.619048 | 0.595238 |
| G6 | 20 | 0.25 | 0.2 | 0.680000 | 0.833333 | 0.783333 | 0.442063 | 0.666667 | 0.666667 |
| G7 | 20 | 0.5 | 0.1 | 0.697778 | 0.800000 | 0.725000 | 0.460317 | 0.619048 | 0.595238 |
| G8 | 20 | 0.5 | 0.2 | 0.716111 | 0.833333 | 0.783333 | 0.484127 | 0.666667 | 0.666667 |

## Selection

Selected: **G8** with `{'K_seed': 20, 'lambda_struct': 0.5, 'lambda_role': 0.2}`.
Selection was performed only by the frozen lexicographic rule.

## Hybrid Reference

Hybrid FileMRR@5: 0.577222
Selected V1 FileMRR@5: 0.716111
FileMRR@5 delta: 0.138889

## Per-task File Rank Changes

Improved: 9; unchanged: 20; worsened: 1.
Hybrid miss@5 to V1 hit@5: pydata__xarray-3677, psf__requests-2931, pylint-dev__pylint-6528.
Hybrid hit@5 to V1 miss@5: none.

## Reproducibility

Status: **PASS**.

Test90 was not accessed. Ablations were not executed.
