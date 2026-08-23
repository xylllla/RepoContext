# RepoContext-v1 Final Method Decision

**Scope: DEV30 ONLY. This is a methodological decision, not a Test result.**

## Decision

- Route: A
- Decision: `freeze_repocontext_v1`
- V2 initiated: `false`
- Final variant: full `V1` with frozen `G8` parameters

## Reasoning

- V1 outperformed frozen Hybrid on primary Dev metrics.
- Role-only produced positive Dev evidence.
- Structure-only produced positive MRR and Symbol evidence.
- Full Role+Structure produced the strongest overall result.
- call, reverse_call, and same_owner had positive MRR contributions.
- import_module was neutral on reported Top-5 aggregate Dev metrics.
- same_file had a tiny mixed file/symbol MRR effect.
- No ablation exposed a sufficiently large and coherent defect to justify a Dev-driven redesign.
- Further redesign on Dev30 would increase overfitting risk.

## Frozen Dev Evidence

| Method | FileMRR@5 | FileHit@5 | FileRecall@5 | SymbolMRR@5 | SymbolHit@5 | SymbolRecall@5 |
|---|---:|---:|---:|---:|---:|---:|
| Frozen Hybrid | 0.577222 | 0.733333 | 0.691667 | 0.400000 | 0.571429 | 0.571429 |
| V1-A Role only | 0.656667 | 0.833333 | 0.783333 | 0.442063 | 0.666667 | 0.666667 |
| V1-B Structure only | 0.621667 | 0.733333 | 0.658333 | 0.447619 | 0.619048 | 0.595238 |
| Selected V1 | 0.716111 | 0.833333 | 0.783333 | 0.484127 | 0.666667 | 0.666667 |

Relation contribution sign: `Metric(V1) - Metric(V1-r)`.

| Relation | FileMRR@5 contribution | SymbolMRR@5 contribution |
|---|---:|---:|
| call | 0.028889 | 0.026190 |
| reverse_call | 0.016111 | 0.035714 |
| import_module | 0.000000 | 0.000000 |
| same_owner | 0.016667 | 0.002381 |
| same_file | -0.002778 | 0.002381 |

## Limitations

- Dev contains 30 tasks.
- Dev contains 3 repositories.
- Selected G8 lies at the upper boundary of every preregistered parameter dimension.
- import_module is structurally dense but had zero observable effect on current Top-5 aggregate Dev metrics.
- same_file has a tiny mixed file/symbol MRR contribution.
- The static structural graph uses conservative one-hop resolution.
- Some source files are not parseable by the runtime AST grammar, while Phase 7C.1 established 100% formal structural coverage and no Dev Gold intersection.
- Dev results cannot establish generalization.

## Freeze

- Method fingerprint: `848a40d4cb1f89a97e4f176245fc39f32c7955ee8ad56e35b5961422035f34b8`
- Test90 accessed: `false`
- Phase 8 permits one final locked evaluation campaign and no tuning.
