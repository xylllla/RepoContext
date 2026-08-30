# Phase 8C Approved Claims

## Claim Terms

- Higher on Test90: all six preregistered aggregate Test90 point estimates were higher for RepoContext-v1 than for Hybrid RRF.
- Consistent improvement: the aggregate direction was positive across all six primary metrics, but this does not mean every task or repository improved.
- Statistically significant improvement: use this phrase only for the Holm-significant metrics listed in the research-report wording below.

## README

On the frozen, repository-disjoint Test90 split, RepoContext-v1 achieved higher aggregate file-level and complete-symbol retrieval scores than the frozen Hybrid RRF baseline.

## Research Report

RepoContext-v1 improved all six preregistered aggregate Test90 metrics over Hybrid RRF. Under the frozen paired testing protocol with Holm correction across six hypotheses, statistically significant improvements were observed for: file FileMRR@5, file FileHit@5, file FileRecall@5, symbol_complete SymbolMRR@5. Metrics that did not pass Holm correction are reported as higher observed scores, not statistically significant improvements.

## Resume

Designed a structure-aware repository-level code context retrieval method and evaluated it once on a frozen, repository-disjoint 90-task test set, obtaining higher aggregate file and complete-symbol retrieval metrics than a BM25+Dense RRF hybrid baseline.

## Interview Explanation

The method was selected on Dev30, frozen before Test90, and then evaluated once. Test90 showed higher aggregate performance on all six primary metrics; corrected significance was limited to the metrics explicitly listed in the research-report wording above.

## Guardrails

Do not claim a full call graph, universal superiority, end-to-end coding-agent success, or causal proof for individual structural relations. Repository and difficulty slices are descriptive and were not used for tuning.
