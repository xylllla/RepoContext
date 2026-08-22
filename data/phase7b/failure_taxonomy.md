# Phase 7B Human Failure Taxonomy

This is a human-auditable diagnostic taxonomy over Phase 7A evidence. Labels are hypotheses, not causal proof.
Tasks may have multiple labels, and a retained diagnostic task may have no failure label.

## Label Definitions

- **F1 lexical_structural_entanglement**: RepoContext-v0 lexical scoring already contains serialized structural metadata before explicit structure bonuses, making lexical and structural effects duplicated or hard to separate.
- **F2 missing_structural_propagation**: A relevant candidate is structurally related to a stronger seed, but RepoContext-v0 does not transfer relevance between candidates.
- **F3 candidate_role_confusion**: Test or support candidates compete with implementation candidates without an explicit role-aware signal.
- **F4 signal_scale_imbalance**: Raw BM25 and its multiplicative type-prior effect operate at a materially larger scale than bounded additive structure signals.
- **F5 indirect_cross_structural_localization**: The issue describes an API or behavior whose edited implementation is reached only through an indirect file, owner, call, or module relation.

## Task Records

### pydata__xarray-2905

- Repo: `pydata/xarray`
- Diagnostic categories: repocontext_wins_over_bm25
- Human failure labels: none
- Confidence: low
- Gold file ranks: `{"bm25": null, "dense_coderank": null, "hybrid_rrf": 1, "path": null, "random": null, "structure": 4}`
- Evidence:
  - RepoContext is the only one of BM25 and RepoContext to place a gold file in top five, at rank 4; Hybrid ranks it first.
  - The retrieved Variable class receives structure-document and metadata support, but the exact as_compatible_data symbol is not the top-five candidate.
  - This is a positive counterexample rather than evidence of a confirmed failure mode.
- Notes: No failure label is assigned. The case is retained to audit when v0's broad class-level structural evidence is helpful.

### pylint-dev__pylint-4551

- Repo: `pylint-dev/pylint`
- Diagnostic categories: all_major_method_failure
- Human failure labels: F2 missing_structural_propagation, F3 candidate_role_confusion, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: high
- Gold file ranks: `{"bm25": null, "dense_coderank": null, "hybrid_rrf": null, "path": null, "random": null, "structure": null}`
- Evidence:
  - The edit spans four pyreverse implementation files, while every major method misses at FileHit@5.
  - Two test candidates appear in the RepoContext top five, but the first recorded gold-file candidate is at rank 113.
  - Top-candidate BM25 is 97.571 versus 48.915 for the first recorded gold-file candidate; bounded additive signals do not close the gap.
- Notes: The multi-file UML/type-hint behavior is consistent with indirect localization and cross-file propagation needs.

### psf__requests-1724

- Repo: `psf/requests`
- Diagnostic categories: dense_wins_over_repocontext, hybrid_wins_over_repocontext
- Human failure labels: F2 missing_structural_propagation, F3 candidate_role_confusion, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: high
- Gold file ranks: `{"bm25": null, "dense_coderank": 2, "hybrid_rrf": 3, "path": null, "random": null, "structure": null}`
- Evidence:
  - Dense and Hybrid retrieve the gold file at ranks 2 and 3; RepoContext places Session.request just outside top five at rank 6.
  - requests.api.request is rank 2 and delegates request handling toward Session.request, but no candidate-to-candidate support is transferred.
  - Two test candidates occupy the RepoContext top five, including the rank-1 class candidate.
- Notes: A bounded role signal or one-hop API-to-implementation propagation could plausibly change this near-boundary case; no causal claim is made.

### pydata__xarray-3095

- Repo: `pydata/xarray`
- Diagnostic categories: dense_wins_over_repocontext, hybrid_wins_over_repocontext
- Human failure labels: F2 missing_structural_propagation, F3 candidate_role_confusion, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: high
- Gold file ranks: `{"bm25": null, "dense_coderank": 5, "hybrid_rrf": 5, "path": null, "random": 5, "structure": null}`
- Evidence:
  - Dataset.copy and DataArray.copy rank 1 and 3, while the gold IndexVariable.copy method ranks 36.
  - Two test methods occupy ranks 2 and 4.
  - The public copy methods and internal index adapter are behaviorally connected, but v0 only scores their query overlap independently.
- Notes: This is a representative public-API-to-internal-storage localization case.

### pylint-dev__pylint-4604

- Repo: `pylint-dev/pylint`
- Diagnostic categories: all_major_method_failure
- Human failure labels: F2 missing_structural_propagation, F3 candidate_role_confusion, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: high
- Gold file ranks: `{"bm25": null, "dense_coderank": null, "hybrid_rrf": null, "path": null, "random": 3, "structure": null}`
- Evidence:
  - All five RepoContext top candidates are under tests/ or pylint/testutils paths.
  - VariablesChecker.leave_functiondef records a call/name reference to _store_type_annotation_node but ranks 42, while the exact gold method is not in the recorded gold-file top ten.
  - The query names unused-import behavior, but the edit target stores type-annotation nodes in another stage of checker processing.
- Notes: This is the strongest candidate-role-confusion example and also exposes the absence of reverse-call propagation.

### psf__requests-1766

- Repo: `psf/requests`
- Diagnostic categories: repocontext_hurt_relative_to_bm25, dense_wins_over_repocontext, hybrid_wins_over_repocontext
- Human failure labels: F1 lexical_structural_entanglement, F4 signal_scale_imbalance
- Confidence: high
- Gold file ranks: `{"bm25": 4, "dense_coderank": 1, "hybrid_rrf": 1, "path": 1, "random": null, "structure": null}`
- Evidence:
  - BM25, Dense, Hybrid, and Path hit requests/auth.py, but RepoContext misses it at top five.
  - The lexical phrase quoted header strongly promotes unquote_header_value to rank 1; the exact build_digest_header method ranks 34.
  - RepoContext's BM25 already includes calls/imports/methods before explicit metadata-overlap bonuses are added.
- Notes: The evidence supports lexical duplication and scale effects more directly than missing graph propagation.

### pydata__xarray-3305

- Repo: `pydata/xarray`
- Diagnostic categories: repocontext_hurt_relative_to_bm25, hybrid_wins_over_repocontext
- Human failure labels: F1 lexical_structural_entanglement, F2 missing_structural_propagation, F3 candidate_role_confusion, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: high
- Gold file ranks: `{"bm25": 4, "dense_coderank": null, "hybrid_rrf": 1, "path": null, "random": null, "structure": null}`
- Evidence:
  - BM25 and Hybrid hit the gold at ranks 4 and 1, while RepoContext ranks Dataset.quantile at 10.
  - Three print_versions.py support candidates occupy ranks 1, 2, and 4 due issue-template/environment text.
  - The public DataArray.quantile behavior crosses Dataset.quantile and Variable.quantile ownership/call boundaries.
- Notes: Both role confusion and missing propagation are visible, with lexical scale keeping support candidates above the gold methods.

### psf__requests-2317

- Repo: `psf/requests`
- Diagnostic categories: hybrid_wins_over_repocontext
- Human failure labels: F4 signal_scale_imbalance
- Confidence: medium
- Gold file ranks: `{"bm25": null, "dense_coderank": null, "hybrid_rrf": 4, "path": null, "random": null, "structure": null}`
- Evidence:
  - Hybrid reaches requests/sessions.py at rank 4, while RepoContext ranks response, cookie, and connection-pool candidates above it.
  - The issue names sessions.py and method conversion directly, but v0's broad structural document does not preserve that localization signal.
  - Session-related gold-file candidates begin at rank 19 despite matching imports and method metadata.
- Notes: The issue explicitly names sessions.py, so this record is not labeled as indirect localization; available evidence does not identify one decisive missing edge.

### pydata__xarray-3677

- Repo: `pydata/xarray`
- Diagnostic categories: all_major_method_failure
- Human failure labels: F2 missing_structural_propagation, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: high
- Gold file ranks: `{"bm25": null, "dense_coderank": null, "hybrid_rrf": null, "path": null, "random": null, "structure": null}`
- Evidence:
  - The query explicitly concerns Dataset.merge, but the RepoContext top three are merge.py helpers and the gold Dataset.merge method remains outside top five.
  - dataset_merge_method is rank 3 and is structurally adjacent to the public Dataset.merge API, but v0 cannot propagate from the helper seed to its caller/owner.
  - Top BM25 scores exceed 266 while bounded path/symbol/dependency additions are small by comparison.
- Notes: The retrieved helpers are semantically relevant, so this is not simple topical failure; it is localization within a call boundary.

### psf__requests-6028

- Repo: `psf/requests`
- Diagnostic categories: hybrid_wins_over_repocontext
- Human failure labels: F3 candidate_role_confusion, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: high
- Gold file ranks: `{"bm25": null, "dense_coderank": null, "hybrid_rrf": 5, "path": null, "random": null, "structure": null}`
- Evidence:
  - Hybrid reaches requests/utils.py at rank 5; RepoContext ranks requests/help.py at positions 1-3.
  - System-information text in the issue strongly promotes help/version support code.
  - Proxy-authentication behavior maps indirectly to prepend_scheme_if_needed rather than a symbol named by the query.
- Notes: The frozen path-only role rule treats help.py as other/support; this signal remains additive and does not filter it from the candidate universe.

### pylint-dev__pylint-7080

- Repo: `pylint-dev/pylint`
- Diagnostic categories: all_major_method_failure
- Human failure labels: F3 candidate_role_confusion, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: high
- Gold file ranks: `{"bm25": null, "dense_coderank": null, "hybrid_rrf": null, "path": null, "random": null, "structure": null}`
- Evidence:
  - Four of the RepoContext top five are test candidates and one is documentation/support.
  - Issue-output message text drives unrelated attribute-defined-outside-init candidates to BM25 scores above 5,800, while the exact gold function ranks 5,134.
  - The multiplicative method/function prior amplifies the already dominant lexical score by hundreds of points.
- Notes: The recursive ignore-path behavior maps indirectly to expand_modules._is_ignored_file, while noisy issue output dominates retrieval.

### pydata__xarray-4629

- Repo: `pydata/xarray`
- Diagnostic categories: repocontext_hurt_relative_to_bm25, dense_wins_over_repocontext, hybrid_wins_over_repocontext
- Human failure labels: F1 lexical_structural_entanglement, F2 missing_structural_propagation, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: high
- Gold file ranks: `{"bm25": 4, "dense_coderank": 1, "hybrid_rrf": 1, "path": null, "random": null, "structure": null}`
- Evidence:
  - BM25 and Hybrid rank the gold file at 4 and 1, while RepoContext ranks merge_attrs at 14.
  - The RepoContext top results are combine/concat entry points related to merge behavior, not random topics.
  - Top BM25 scores are 325-400 and type-prior effects are about 40-49, substantially above path/symbol/dependency additions.
- Notes: The candidates suggest a missed transfer from high-relevance merge consumers to the lower-level merge_attrs implementation.

### pylint-dev__pylint-8898

- Repo: `pylint-dev/pylint`
- Diagnostic categories: dense_wins_over_repocontext
- Human failure labels: F2 missing_structural_propagation, F3 candidate_role_confusion, F4 signal_scale_imbalance, F5 indirect_cross_structural_localization
- Confidence: medium
- Gold file ranks: `{"bm25": null, "dense_coderank": 5, "hybrid_rrf": null, "path": null, "random": null, "structure": null}`
- Evidence:
  - Dense reaches a gold file at rank 5, while RepoContext is dominated by configuration initialization and argument-manager candidates.
  - Two pylint/testutils candidates occupy ranks 4 and 5.
  - The edited regexp transformer is downstream of option/configuration parsing, but exact resolvable structural edges are not recorded in Phase 7A evidence.
- Notes: The indirect relation is plausible but less directly evidenced than in the xarray copy and Dataset.merge cases.

### pydata__xarray-4687

- Repo: `pydata/xarray`
- Diagnostic categories: dense_wins_over_repocontext
- Human failure labels: F3 candidate_role_confusion, F4 signal_scale_imbalance
- Confidence: high
- Gold file ranks: `{"bm25": null, "dense_coderank": 5, "hybrid_rrf": null, "path": null, "random": null, "structure": null}`
- Evidence:
  - Dense retrieves computation.py at rank 5; RepoContext instead ranks print_versions.py functions first and second.
  - Issue-template and environment-report language supplies strong lexical evidence for support files unrelated to the implementation target.
  - The exact where symbol does not appear among the first recorded gold-file candidates, while BM25 dominates every displayed decomposition.
- Notes: This is a support-role and issue-boilerplate failure; no graph claim is required to explain the observed ranking pattern.
