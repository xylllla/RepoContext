# RepoContext Phase 7C.3

## Frozen Variants

| ID | Variant | FileMRR@5 | FileHit@5 | FileRecall@5 | SymbolMRR@5 | SymbolHit@5 | SymbolRecall@5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A0 | B0 | 0.577222 | 0.733333 | 0.691667 | 0.400000 | 0.571429 | 0.571429 |
| A1 | V1-A | 0.656667 | 0.833333 | 0.783333 | 0.442063 | 0.666667 | 0.666667 |
| A2 | V1-B | 0.621667 | 0.733333 | 0.658333 | 0.447619 | 0.619048 | 0.595238 |
| A3 | V1 | 0.716111 | 0.833333 | 0.783333 | 0.484127 | 0.666667 | 0.666667 |
| A4 | V1-call | 0.687222 | 0.833333 | 0.783333 | 0.457937 | 0.666667 | 0.666667 |
| A5 | V1-reverse-call | 0.700000 | 0.833333 | 0.783333 | 0.448413 | 0.666667 | 0.666667 |
| A6 | V1-import | 0.716111 | 0.833333 | 0.783333 | 0.484127 | 0.666667 | 0.666667 |
| A7 | V1-owner | 0.699444 | 0.833333 | 0.783333 | 0.481746 | 0.666667 | 0.666667 |
| A8 | V1-same-file | 0.718889 | 0.833333 | 0.783333 | 0.481746 | 0.666667 | 0.666667 |

## Relation Contribution

Contribution is defined as `Metric(V1) - Metric(V1-r)`. Positive means removal hurts; negative means removal helps.

| Relation | FileMRR@5 | FileHit@5 | FileRecall@5 | SymbolMRR@5 | SymbolHit@5 | SymbolRecall@5 |
| --- | --- | --- | --- | --- | --- | --- |
| call | 0.028889 | 0.000000 | 0.000000 | 0.026190 | 0.000000 | 0.000000 |
| reverse_call | 0.016111 | 0.000000 | 0.000000 | 0.035714 | 0.000000 | 0.000000 |
| import_module | 0.000000 | 0.000000 | 0.000000 | 0.000000 | 0.000000 | 0.000000 |
| same_owner | 0.016667 | 0.000000 | 0.000000 | 0.002381 | 0.000000 | 0.000000 |
| same_file | -0.002778 | 0.000000 | 0.000000 | 0.002381 | 0.000000 | 0.000000 |

## Interpretation Guardrails

- Role gating depends on activity, while structural propagation can activate candidates; component deltas are not an additive or causally independent decomposition.
- G8 lies at the upper boundary of all three preregistered dimensions; the grid was not expanded.
- No relation was removed and no parameter was changed after observing ablations.

## Per-task Effects

- `call`: improved 2, unchanged 26, worsened 2.
- `reverse_call`: improved 3, unchanged 25, worsened 2.
- `import_module`: improved 0, unchanged 30, worsened 0.
- `same_owner`: improved 0, unchanged 29, worsened 1.
- `same_file`: improved 1, unchanged 29, worsened 0.

## Reproducibility

Status: **PASS**.

Test90 was not accessed. No retuning, grid expansion, or V2 redesign was performed.
