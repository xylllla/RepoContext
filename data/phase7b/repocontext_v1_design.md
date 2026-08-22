# RepoContext-v1 Method Design Freeze

Status: **design frozen, not implemented**. `implementation_semantics_status = frozen_before_phase7c`.
These are pre-implementation clarifications, not result-driven tuning. Dataset v1, Gold, Baseline Suite v1, and Evaluation Protocol v0.1 remain frozen. Test90 was not accessed.

## Problem Diagnosis

- RepoContext-v0 entangles structural metadata with its internal lexical BM25 document
- raw BM25 and multiplicative type priors are not scale-compatible with small additive structure bonuses
- v0 uses query-to-metadata overlap but no candidate-to-candidate structural relevance propagation
- candidate roles are not represented even though Dataset v1 targets implementation localization

## RepoContext-v0 Lexical Entanglement

- Frozen BM25 fields: `file_path, chunk_type, symbol, text`.
- RepoContext-v0 internal BM25 fields: `file_path, chunk_type, symbol, calls, imports, methods, text`.
- calls and imports are serialized into the internal BM25 document and are also scored by explicit query-token overlap bonuses.
- methods metadata is serialized into internal BM25 for class chunks without a separately exposed methods contribution.
- the internal BM25 score is therefore not a text-only lexical control and cannot isolate the marginal effect of structure metadata.

## Signal Scale Audit

| Group | Signal | Mean | Median | P25 | P75 | Max |
|---|---|---:|---:|---:|---:|---:|
| gold_candidates | bm25 | 176.5321 | 129.1811 | 76.2018 | 203.4383 | 1343.4194 |
| gold_candidates | path | 0.7648 | 0.9000 | 0.6000 | 0.9000 | 1.2000 |
| gold_candidates | symbol | 0.9190 | 0.7500 | 0.0000 | 1.5000 | 5.2500 |
| gold_candidates | call | 2.1863 | 1.7500 | 1.0500 | 2.8000 | 16.1000 |
| gold_candidates | import | 1.7838 | 1.4000 | 0.9500 | 2.8000 | 4.6000 |
| gold_candidates | dependency | 3.9701 | 3.4250 | 2.2500 | 5.0125 | 19.9000 |
| gold_candidates | compact_bonus | 0.1496 | 0.2500 | 0.0000 | 0.2500 | 0.2500 |
| gold_candidates | type_prior_effect | 22.8951 | 16.8640 | 10.1449 | 28.7973 | 162.2483 |
| top_false_positives | bm25 | 440.9021 | 182.5465 | 114.9827 | 329.2492 | 6343.9829 |
| top_false_positives | path | 0.7220 | 0.6000 | 0.3750 | 0.9000 | 2.1000 |
| top_false_positives | symbol | 0.9450 | 0.7500 | 0.0000 | 1.5000 | 4.5000 |
| top_false_positives | call | 3.1943 | 2.1000 | 1.0500 | 3.8500 | 19.9500 |
| top_false_positives | import | 1.6000 | 1.4000 | 0.6000 | 2.0000 | 5.8000 |
| top_false_positives | dependency | 4.7943 | 3.8000 | 2.0250 | 5.9250 | 25.7500 |
| top_false_positives | compact_bonus | 0.1233 | 0.0000 | 0.0000 | 0.2500 | 0.2500 |
| top_false_positives | type_prior_effect | 59.3413 | 22.2041 | 13.5582 | 39.4105 | 952.1749 |

The table reports recorded candidate occurrences. Type-prior effect is `pre_prior_score * (type_prior - 1)`. These are descriptive statistics only; no weights were tuned.

## Candidate Role Audit

Across 150 RepoContext top-five false positives: `{"implementation": 98, "other/support": 20, "test": 32}`.
The classifier uses candidate paths only and never removes candidates.

## Available Structural Relations

- **file_membership**: available_directly; evidence: CodeChunk.file_path; limitations: none for membership; file chunks are only emitted when no other AST chunks exist.
- **class_method_ownership**: available_directly; evidence: method symbol Class.method and metadata.parent; class metadata.methods; limitations: class metadata.methods records synchronous immediate methods only.
- **same_class**: derivable; evidence: group method chunks by file_path and metadata.parent; limitations: nested classes and inherited ownership are not modeled.
- **same_file**: derivable; evidence: group chunks by CodeChunk.file_path; limitations: large files create high-degree noisy neighborhoods.
- **call_name_mentions**: available_directly; evidence: CodeChunk.metadata.calls; limitations: contains non-call identifiers and unqualified attribute names; targets are unresolved.
- **resolved_call**: derivable_heuristically; evidence: match call-name mentions to candidate symbol suffixes with file/module/owner context; limitations: ambiguous names, dynamic dispatch, aliases, inheritance, and external calls.
- **reverse_call**: derivable_after_call_resolution; evidence: invert bounded resolved-call adjacency; limitations: inherits every ambiguity of call resolution.
- **import_module**: derivable_heuristically; evidence: map metadata.imports module strings to repository Python paths; limitations: relative imports, re-exports, aliases, packages, and external modules require conservative resolution.
- **callee_caller_graph**: not_currently_available; evidence: RepoIndex stores no resolved edges or reverse adjacency; limitations: requires a new graph-building layer in Phase 7C implementation.

## Two-Stage Architecture

1. Stage 1 uses the frozen BM25 + CodeRankEmbed RRF baseline as lexical-semantic seed relevance.
2. Stage 2 reranks the unchanged candidate universe with bounded one-hop structural support and a bounded path-only role signal.

Formal score: `seed_norm(c) + lambda_struct * structural_support(c) + lambda_role * role_signal(c) * active(c)`.
No final lambda values are selected in Phase 7B.

## Pre-Implementation Semantics Lock

- True call evidence comes only from `ast.Call.func`; arbitrary `ast.Name` and `ast.Attribute` occurrences do not create v1 call edges.
- Call resolution priority is unique same-owner, unique same-file, then unique deterministically imported repository-local module; ambiguity produces no edge and there is no repository-global basename fallback.
- `reverse_call` is exactly the inversion of accepted call edges and has no separate resolver.
- Import-module edges require deterministic repository-local Python module/package resolution; ambiguous, external, dynamic, and unresolved imports create no edge.
- Candidates absent from the frozen Hybrid union have `seed_norm = 0`; only the first `K_seed` Hybrid candidates propagate.
- RepoContext-v0 `metadata.calls` remains unchanged; true-call evidence is v1-only sidecar data.

## Structural Propagation

Per relation: `support_r(c) = clip(sum(seed_norm(s) / max(1, out_degree_r(s)) for s in S_K where edge_r(s, c)), 0, 1)`.
Combined support: `(support_call(c) + support_reverse_call(c) + support_import_module(c) + support_same_owner(c) + support_same_file(c)) / 5`. The denominator is always 5, including ablations.

- **call** (seed caller to conservatively resolved callee): helps move from a caller/API seed to an implementation callee; name resolution is ambiguous; use conservative one-hop resolution and degree normalization.
- **reverse_call** (seed callee to conservatively resolved callers): helps move from a helper seed back to an edited caller; popular helpers create noise; invert only accepted call edges and cap support.
- **import_module** (importer to imported module candidates; reverse direction retained as a separately auditable edge): helps cross module boundaries; broad imports and re-exports are noisy; resolve repository-local modules only and normalize by degree.
- **same_owner** (class to methods and method to owning class/sibling methods): helps connect class and method candidates; large classes can over-propagate; restrict to one owner group and normalize.
- **same_file** (seed to candidates sharing file_path): helps localize sibling chunks in a relevant file; large files are noisy; aggregate by file without pairwise expansion and cap support.

## Candidate Role Signal

- `implementation`: +1 feature value.
- `test`: -1 feature value.
- `other/support`: 0 feature value.
- `active(c) = 1` only when seed or structural support is positive; otherwise role contribution is zero.
- The feature is additive and bounded. Tests remain in the same candidate universe.

## Normalization And Tie-Breaking

- seed_norm: clip(hybrid_rrf_score / (2 / (60 + 1)), 0, 1).
- per_relation_support: sum degree-normalized seed_norm mass over one-hop incoming evidence, then clip to [0, 1].
- structural_support: sum of all five named relation supports divided by fixed denominator 5.
- role_signal: deterministic value in [-1, 1] from candidate path only.
- role_gating: multiply role_signal by active(c); inactive candidates receive zero role contribution.
- prohibited: direct addition of raw BM25, dense cosine, binary overlap, and graph scores.
- Tie-break: final v1 score descending; then frozen Hybrid Stage-1 rank ascending, with missing rank treated as infinity; then candidate identity ascending.

## Ablation Matrix

- **B0**: frozen Hybrid RRF only.
- **V1-A**: Hybrid seed relevance plus role signal; structural support disabled.
- **V1-B**: Hybrid seed relevance plus all structural propagation; role signal disabled.
- **V1**: Hybrid seed relevance plus role signal and all structural propagation.
- **V1-call**: V1 with direct call propagation disabled.
- **V1-reverse-call**: V1 with reverse-call propagation disabled.
- **V1-import**: V1 with import-module propagation disabled.
- **V1-owner**: V1 with same-owner propagation disabled.
- **V1-same-file**: V1 with same-file propagation disabled.
- Every ablation reuses the selected full-V1 hyperparameters; ablation-specific retuning is prohibited.
- A disabled relation contributes zero while the structural denominator remains 5.

## Phase 7C Tuning Protocol

- Frozen grid: `{"K_seed": [10, 20], "lambda_role": [0.1, 0.2], "lambda_struct": [0.25, 0.5]}`.
- Maximum parameter configurations: 8.
- Fixed grid order: `[{"K_seed": 10, "lambda_role": 0.1, "lambda_struct": 0.25}, {"K_seed": 10, "lambda_role": 0.2, "lambda_struct": 0.25}, {"K_seed": 10, "lambda_role": 0.1, "lambda_struct": 0.5}, {"K_seed": 10, "lambda_role": 0.2, "lambda_struct": 0.5}, {"K_seed": 20, "lambda_role": 0.1, "lambda_struct": 0.25}, {"K_seed": 20, "lambda_role": 0.2, "lambda_struct": 0.25}, {"K_seed": 20, "lambda_role": 0.1, "lambda_struct": 0.5}, {"K_seed": 20, "lambda_role": 0.2, "lambda_struct": 0.5}]`.
- Selection: lexicographically maximize FileMRR@5, FileHit@5, FileRecall@5.
- Tie policy: then complete-only SymbolMRR@5, SymbolHit@5, SymbolRecall@5, then fixed grid order.
- Maximum total Dev evaluations including ablations: 17.
- No new parameter values may be introduced after Dev results are observed.

## Development Objective

Primary: FileMRR@5, then FileHit@5, then FileRecall@5. Secondary: complete-only SymbolMRR@5, SymbolHit@5, SymbolRecall@5. Metrics are not collapsed into one scalar.

## Risks And Limitations

- calls metadata is an unresolved identifier inventory rather than a precise call graph
- import resolution is conservative and incomplete for aliases, re-exports, and dynamic imports
- same-file and same-owner relations may spread relevance too broadly without degree normalization
- path roles can misclassify support-like runtime modules such as requests/help.py
- Dev30 is small and repository-limited; Test90 remains locked until the method is frozen
- the current AST chunker is Python-only and does not represent nested functions or a complete inheritance graph
