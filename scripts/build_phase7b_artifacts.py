from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.evaluation.phase7b import (  # noqa: E402
    FAILURE_LABELS,
    build_candidate_role_audit,
    build_evidence_manifest,
    build_signal_scale_audit,
    phase7c_grid,
    validate_taxonomy_records,
)

CORE_PHASE7A_FILES = (
    "candidate_fairness.json",
    "dense_cache_audit.json",
    "dev30_rank_matrix.jsonl",
    "diagnostic_categories.json",
    "difficulty_slices.json",
    "failure_analysis.jsonl",
    "failure_analysis.md",
    "summary.json",
    "dev30_eval/bm25.json",
    "dev30_eval/comparison.json",
    "dev30_eval/dense_coderank.json",
    "dev30_eval/hybrid_rrf.json",
    "dev30_eval/path.json",
    "dev30_eval/random.json",
    "dev30_eval/structure.json",
)

FOCUS_ROLE_TASKS = (
    "pylint-dev__pylint-4604",
    "pylint-dev__pylint-7080",
    "psf__requests-1724",
)

LABEL_DEFINITIONS = {
    "F1 lexical_structural_entanglement": (
        "RepoContext-v0 lexical scoring already contains serialized structural metadata before explicit structure bonuses, "
        "making lexical and structural effects duplicated or hard to separate."
    ),
    "F2 missing_structural_propagation": (
        "A relevant candidate is structurally related to a stronger seed, but RepoContext-v0 does not transfer relevance "
        "between candidates."
    ),
    "F3 candidate_role_confusion": (
        "Test or support candidates compete with implementation candidates without an explicit role-aware signal."
    ),
    "F4 signal_scale_imbalance": (
        "Raw BM25 and its multiplicative type-prior effect operate at a materially larger scale than bounded additive "
        "structure signals."
    ),
    "F5 indirect_cross_structural_localization": (
        "The issue describes an API or behavior whose edited implementation is reached only through an indirect file, "
        "owner, call, or module relation."
    ),
}

HUMAN_ASSESSMENTS: dict[str, dict[str, Any]] = {
    "pylint-dev__pylint-4551": {
        "human_failure_labels": [
            "F2 missing_structural_propagation",
            "F3 candidate_role_confusion",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "high",
        "observations": [
            "The edit spans four pyreverse implementation files, while every major method misses at FileHit@5.",
            "Two test candidates appear in the RepoContext top five, but the first recorded gold-file candidate is at rank 113.",
            "Top-candidate BM25 is 97.571 versus 48.915 for the first recorded gold-file candidate; bounded additive signals do not close the gap.",
        ],
        "notes": "The multi-file UML/type-hint behavior is consistent with indirect localization and cross-file propagation needs.",
    },
    "pylint-dev__pylint-4604": {
        "human_failure_labels": [
            "F2 missing_structural_propagation",
            "F3 candidate_role_confusion",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "high",
        "observations": [
            "All five RepoContext top candidates are under tests/ or pylint/testutils paths.",
            "VariablesChecker.leave_functiondef records a call/name reference to _store_type_annotation_node but ranks 42, while the exact gold method is not in the recorded gold-file top ten.",
            "The query names unused-import behavior, but the edit target stores type-annotation nodes in another stage of checker processing.",
        ],
        "notes": "This is the strongest candidate-role-confusion example and also exposes the absence of reverse-call propagation.",
    },
    "pydata__xarray-3677": {
        "human_failure_labels": [
            "F2 missing_structural_propagation",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "high",
        "observations": [
            "The query explicitly concerns Dataset.merge, but the RepoContext top three are merge.py helpers and the gold Dataset.merge method remains outside top five.",
            "dataset_merge_method is rank 3 and is structurally adjacent to the public Dataset.merge API, but v0 cannot propagate from the helper seed to its caller/owner.",
            "Top BM25 scores exceed 266 while bounded path/symbol/dependency additions are small by comparison.",
        ],
        "notes": "The retrieved helpers are semantically relevant, so this is not simple topical failure; it is localization within a call boundary.",
    },
    "pylint-dev__pylint-7080": {
        "human_failure_labels": [
            "F3 candidate_role_confusion",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "high",
        "observations": [
            "Four of the RepoContext top five are test candidates and one is documentation/support.",
            "Issue-output message text drives unrelated attribute-defined-outside-init candidates to BM25 scores above 5,800, while the exact gold function ranks 5,134.",
            "The multiplicative method/function prior amplifies the already dominant lexical score by hundreds of points.",
        ],
        "notes": "The recursive ignore-path behavior maps indirectly to expand_modules._is_ignored_file, while noisy issue output dominates retrieval.",
    },
    "psf__requests-1724": {
        "human_failure_labels": [
            "F2 missing_structural_propagation",
            "F3 candidate_role_confusion",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "high",
        "observations": [
            "Dense and Hybrid retrieve the gold file at ranks 2 and 3; RepoContext places Session.request just outside top five at rank 6.",
            "requests.api.request is rank 2 and delegates request handling toward Session.request, but no candidate-to-candidate support is transferred.",
            "Two test candidates occupy the RepoContext top five, including the rank-1 class candidate.",
        ],
        "notes": "A bounded role signal or one-hop API-to-implementation propagation could plausibly change this near-boundary case; no causal claim is made.",
    },
    "pydata__xarray-3095": {
        "human_failure_labels": [
            "F2 missing_structural_propagation",
            "F3 candidate_role_confusion",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "high",
        "observations": [
            "Dataset.copy and DataArray.copy rank 1 and 3, while the gold IndexVariable.copy method ranks 36.",
            "Two test methods occupy ranks 2 and 4.",
            "The public copy methods and internal index adapter are behaviorally connected, but v0 only scores their query overlap independently.",
        ],
        "notes": "This is a representative public-API-to-internal-storage localization case.",
    },
    "psf__requests-1766": {
        "human_failure_labels": [
            "F1 lexical_structural_entanglement",
            "F4 signal_scale_imbalance",
        ],
        "confidence": "high",
        "observations": [
            "BM25, Dense, Hybrid, and Path hit requests/auth.py, but RepoContext misses it at top five.",
            "The lexical phrase quoted header strongly promotes unquote_header_value to rank 1; the exact build_digest_header method ranks 34.",
            "RepoContext's BM25 already includes calls/imports/methods before explicit metadata-overlap bonuses are added.",
        ],
        "notes": "The evidence supports lexical duplication and scale effects more directly than missing graph propagation.",
    },
    "pydata__xarray-4629": {
        "human_failure_labels": [
            "F1 lexical_structural_entanglement",
            "F2 missing_structural_propagation",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "high",
        "observations": [
            "BM25 and Hybrid rank the gold file at 4 and 1, while RepoContext ranks merge_attrs at 14.",
            "The RepoContext top results are combine/concat entry points related to merge behavior, not random topics.",
            "Top BM25 scores are 325-400 and type-prior effects are about 40-49, substantially above path/symbol/dependency additions.",
        ],
        "notes": "The candidates suggest a missed transfer from high-relevance merge consumers to the lower-level merge_attrs implementation.",
    },
    "pylint-dev__pylint-8898": {
        "human_failure_labels": [
            "F2 missing_structural_propagation",
            "F3 candidate_role_confusion",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "medium",
        "observations": [
            "Dense reaches a gold file at rank 5, while RepoContext is dominated by configuration initialization and argument-manager candidates.",
            "Two pylint/testutils candidates occupy ranks 4 and 5.",
            "The edited regexp transformer is downstream of option/configuration parsing, but exact resolvable structural edges are not recorded in Phase 7A evidence.",
        ],
        "notes": "The indirect relation is plausible but less directly evidenced than in the xarray copy and Dataset.merge cases.",
    },
    "pydata__xarray-4687": {
        "human_failure_labels": [
            "F3 candidate_role_confusion",
            "F4 signal_scale_imbalance",
        ],
        "confidence": "high",
        "observations": [
            "Dense retrieves computation.py at rank 5; RepoContext instead ranks print_versions.py functions first and second.",
            "Issue-template and environment-report language supplies strong lexical evidence for support files unrelated to the implementation target.",
            "The exact where symbol does not appear among the first recorded gold-file candidates, while BM25 dominates every displayed decomposition.",
        ],
        "notes": "This is a support-role and issue-boilerplate failure; no graph claim is required to explain the observed ranking pattern.",
    },
    "pydata__xarray-3305": {
        "human_failure_labels": [
            "F1 lexical_structural_entanglement",
            "F2 missing_structural_propagation",
            "F3 candidate_role_confusion",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "high",
        "observations": [
            "BM25 and Hybrid hit the gold at ranks 4 and 1, while RepoContext ranks Dataset.quantile at 10.",
            "Three print_versions.py support candidates occupy ranks 1, 2, and 4 due issue-template/environment text.",
            "The public DataArray.quantile behavior crosses Dataset.quantile and Variable.quantile ownership/call boundaries.",
        ],
        "notes": "Both role confusion and missing propagation are visible, with lexical scale keeping support candidates above the gold methods.",
    },
    "psf__requests-2317": {
        "human_failure_labels": [
            "F4 signal_scale_imbalance",
        ],
        "confidence": "medium",
        "observations": [
            "Hybrid reaches requests/sessions.py at rank 4, while RepoContext ranks response, cookie, and connection-pool candidates above it.",
            "The issue names sessions.py and method conversion directly, but v0's broad structural document does not preserve that localization signal.",
            "Session-related gold-file candidates begin at rank 19 despite matching imports and method metadata.",
        ],
        "notes": "The issue explicitly names sessions.py, so this record is not labeled as indirect localization; available evidence does not identify one decisive missing edge.",
    },
    "psf__requests-6028": {
        "human_failure_labels": [
            "F3 candidate_role_confusion",
            "F4 signal_scale_imbalance",
            "F5 indirect_cross_structural_localization",
        ],
        "confidence": "high",
        "observations": [
            "Hybrid reaches requests/utils.py at rank 5; RepoContext ranks requests/help.py at positions 1-3.",
            "System-information text in the issue strongly promotes help/version support code.",
            "Proxy-authentication behavior maps indirectly to prepend_scheme_if_needed rather than a symbol named by the query.",
        ],
        "notes": "The frozen path-only role rule treats help.py as other/support; this signal remains additive and does not filter it from the candidate universe.",
    },
    "pydata__xarray-2905": {
        "human_failure_labels": [],
        "confidence": "low",
        "observations": [
            "RepoContext is the only one of BM25 and RepoContext to place a gold file in top five, at rank 4; Hybrid ranks it first.",
            "The retrieved Variable class receives structure-document and metadata support, but the exact as_compatible_data symbol is not the top-five candidate.",
            "This is a positive counterexample rather than evidence of a confirmed failure mode.",
        ],
        "notes": "No failure label is assigned. The case is retained to audit when v0's broad class-level structural evidence is helpful.",
    },
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build Phase 7B diagnostic and method-design artifacts.")
    parser.add_argument("--phase7a-dir", default="data/phase7a")
    parser.add_argument("--output-dir", default="data/phase7b")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    phase7a = Path(args.phase7a_dir)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)

    failure_rows = _read_jsonl(phase7a / "failure_analysis.jsonl")
    taxonomy_records = _build_taxonomy_records(failure_rows)
    validate_taxonomy_records(taxonomy_records)

    manifest = build_evidence_manifest(phase7a, CORE_PHASE7A_FILES, workspace_root=ROOT)
    signal_audit = build_signal_scale_audit(failure_rows)
    role_audit = build_candidate_role_audit(failure_rows, focus_instance_ids=FOCUS_ROLE_TASKS)
    lexical_audit = _lexical_entanglement_audit()
    relation_inventory = _relation_inventory()
    spec = _v1_specification()

    _write_json(output / "phase7a_evidence_manifest.json", manifest)
    _write_jsonl(output / "failure_taxonomy.jsonl", taxonomy_records)
    _write_text(output / "failure_taxonomy.md", _taxonomy_markdown(taxonomy_records))
    _write_json(output / "lexical_entanglement_audit.json", lexical_audit)
    _write_json(output / "signal_scale_audit.json", signal_audit)
    _write_json(output / "candidate_role_audit.json", role_audit)
    _write_json(output / "structural_relation_inventory.json", relation_inventory)
    _write_json(output / "repocontext_v1_spec.json", spec)
    _write_text(
        output / "repocontext_v1_design.md",
        _design_markdown(spec, lexical_audit, signal_audit, role_audit, relation_inventory),
    )
    _write_json(
        output / "summary.json",
        {
            "phase": "7B",
            "status": "design_frozen_unimplemented",
            "phase7a_evidence_file_count": manifest["file_count"],
            "taxonomy_task_count": len(taxonomy_records),
            "signal_scale_gold_candidate_count": signal_audit["groups"]["gold_candidates"]["candidate_count"],
            "signal_scale_false_positive_count": signal_audit["groups"]["top_false_positives"]["candidate_count"],
            "candidate_role_counts": role_audit["counts"],
            "test90_accessed": False,
            "retrieval_rerun": False,
            "ranking_behavior_modified": False,
            "repocontext_v1_implemented": False,
            "phase7c_entered": False,
        },
    )

    for path in sorted(output.iterdir()):
        print(path)
    return 0


def _build_taxonomy_records(failure_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows_by_id = {row["instance_id"]: row for row in failure_rows}
    missing = sorted(set(HUMAN_ASSESSMENTS) - set(rows_by_id))
    if missing:
        raise ValueError(f"Human assessments are missing Phase 7A evidence rows: {missing}")
    records: list[dict[str, Any]] = []
    for row in failure_rows:
        assessment = HUMAN_ASSESSMENTS.get(row["instance_id"])
        if assessment is None:
            continue
        ranks = {
            method: values["best_gold_file_rank"]
            for method, values in row["method_ranks"].items()
        }
        records.append(
            {
                "instance_id": row["instance_id"],
                "repo": row["repo"],
                "evidence": {
                    "diagnostic_categories": list(row["categories"]),
                    "gold_edit_files": list(row["gold_edit_files"]),
                    "gold_edit_symbols": list(row["gold_edit_symbols"]),
                    "best_gold_file_rank_by_method": ranks,
                    "observations": list(assessment["observations"]),
                },
                "human_failure_labels": list(assessment["human_failure_labels"]),
                "confidence": assessment["confidence"],
                "notes": assessment["notes"],
            }
        )
    return records


def _lexical_entanglement_audit() -> dict[str, Any]:
    return {
        "phase": "7B",
        "status": "confirmed_from_code_and_frozen_config",
        "frozen_bm25": {
            "indexed_fields": ["file_path", "chunk_type", "symbol", "text"],
            "code_reference": "repo_context/retrievers.py:BM25Retriever._document",
            "manifest_reference": "experiments/baselines_v1_manifest.json:methods.bm25.algorithm_config.indexed_fields",
        },
        "repocontext_v0_internal_bm25": {
            "indexed_fields": ["file_path", "chunk_type", "symbol", "calls", "imports", "methods", "text"],
            "code_reference": "repo_context/retrievers.py:StructureAwareRetriever._document",
            "manifest_reference": "experiments/baselines_v1_manifest.json:methods.structure.algorithm_config.indexed_fields",
        },
        "confirmed_entanglement": [
            "calls and imports are serialized into the internal BM25 document and are also scored by explicit query-token overlap bonuses",
            "methods metadata is serialized into internal BM25 for class chunks without a separately exposed methods contribution",
            "the internal BM25 score is therefore not a text-only lexical control and cannot isolate the marginal effect of structure metadata",
        ],
        "metadata_semantics": {
            "calls": "_called_names includes ast.Call targets plus every ast.Name and ast.Attribute below the node; it is an identifier inventory, not a resolved call graph",
            "imports": "file-level imports are copied into class/function/method metadata; aliases and resolved target files are not retained",
            "methods": "class chunks list immediate ast.FunctionDef child names; async methods are not included in this list",
        },
        "repocontext_v0_modified": False,
    }


def _relation_inventory() -> dict[str, Any]:
    return {
        "phase": "7B",
        "repo_index_shape": "flat list of CodeChunk objects; no graph adjacency is stored",
        "relations": [
            {
                "relation": "file_membership",
                "status": "available_directly",
                "evidence": "CodeChunk.file_path",
                "limitations": "none for membership; file chunks are only emitted when no other AST chunks exist",
            },
            {
                "relation": "class_method_ownership",
                "status": "available_directly",
                "evidence": "method symbol Class.method and metadata.parent; class metadata.methods",
                "limitations": "class metadata.methods records synchronous immediate methods only",
            },
            {
                "relation": "same_class",
                "status": "derivable",
                "evidence": "group method chunks by file_path and metadata.parent",
                "limitations": "nested classes and inherited ownership are not modeled",
            },
            {
                "relation": "same_file",
                "status": "derivable",
                "evidence": "group chunks by CodeChunk.file_path",
                "limitations": "large files create high-degree noisy neighborhoods",
            },
            {
                "relation": "call_name_mentions",
                "status": "available_directly",
                "evidence": "CodeChunk.metadata.calls",
                "limitations": "contains non-call identifiers and unqualified attribute names; targets are unresolved",
            },
            {
                "relation": "resolved_call",
                "status": "derivable_heuristically",
                "evidence": "match call-name mentions to candidate symbol suffixes with file/module/owner context",
                "limitations": "ambiguous names, dynamic dispatch, aliases, inheritance, and external calls",
            },
            {
                "relation": "reverse_call",
                "status": "derivable_after_call_resolution",
                "evidence": "invert bounded resolved-call adjacency",
                "limitations": "inherits every ambiguity of call resolution",
            },
            {
                "relation": "import_module",
                "status": "derivable_heuristically",
                "evidence": "map metadata.imports module strings to repository Python paths",
                "limitations": "relative imports, re-exports, aliases, packages, and external modules require conservative resolution",
            },
            {
                "relation": "callee_caller_graph",
                "status": "not_currently_available",
                "evidence": "RepoIndex stores no resolved edges or reverse adjacency",
                "limitations": "requires a new graph-building layer in Phase 7C implementation",
            },
        ],
    }


def _v1_specification() -> dict[str, Any]:
    return {
        "method_id": "repocontext_v1",
        "phase": "7B",
        "status": "design_frozen_unimplemented",
        "implementation_semantics_status": "frozen_before_phase7c",
        "clarification_provenance": "pre-implementation specification lock; no retrieval or result-driven tuning",
        "problem_diagnosis": [
            "RepoContext-v0 entangles structural metadata with its internal lexical BM25 document",
            "raw BM25 and multiplicative type priors are not scale-compatible with small additive structure bonuses",
            "v0 uses query-to-metadata overlap but no candidate-to-candidate structural relevance propagation",
            "candidate roles are not represented even though Dataset v1 targets implementation localization",
        ],
        "candidate_universe": "the unchanged EvaluationCase RepoIndex; no candidate is removed by role or structure",
        "stage_1": {
            "name": "frozen_hybrid_seed_relevance",
            "source": "Baseline Suite v1 hybrid_rrf",
            "components": ["frozen BM25", "frozen Dense CodeRankEmbed"],
            "rrf_k": 60,
            "source_depth": 100,
            "seed_norm": "clip(hybrid_rrf_score(c) / (2 / (60 + 1)), 0, 1)",
            "candidate_absent_from_hybrid_union": "seed_norm(c) = 0",
            "seed_depth_parameter": "K_seed selected only by the frozen Phase 7C grid",
            "seed_set": "the first K_seed candidates in the frozen Hybrid ranking; no other propagation seeds",
            "output": "bounded seed relevance and an ordered seed set",
        },
        "stage_2": {
            "name": "bounded_structure_role_reranking",
            "score": "seed_norm(c) + lambda_struct * structural_support(c) + lambda_role * role_signal(c) * active(c)",
            "weights": "lambda_struct and lambda_role are intentionally unselected in Phase 7B",
            "structural_neighborhood": "one hop from the top-K_seed Stage-1 seeds within the same RepoIndex",
            "relations": ["call", "reverse_call", "import_module", "same_owner", "same_file"],
            "structural_denominator": 5,
            "disabled_relation_semantics": "support_r(c) = 0; denominator remains 5",
            "per_relation_formula": (
                "support_r(c) = clip(sum(seed_norm(s) / max(1, out_degree_r(s)) "
                "for s in S_K where edge_r(s, c)), 0, 1)"
            ),
            "structural_formula": (
                "(support_call(c) + support_reverse_call(c) + support_import_module(c) + "
                "support_same_owner(c) + support_same_file(c)) / 5"
            ),
            "propagation_constraints": [
                "one hop only",
                "only S_K candidates originate propagation",
                "no recursive propagation",
                "no Gold",
                "no query-token structure bonus",
            ],
            "propagation_direction": {
                "call": "seed caller to conservatively resolved callee",
                "reverse_call": "seed callee to conservatively resolved callers",
                "import_module": "importer to imported module candidates; reverse direction retained as a separately auditable edge",
                "same_owner": "class to methods and method to owning class/sibling methods",
                "same_file": "seed to candidates sharing file_path",
            },
            "role_signal": {
                "implementation": 1.0,
                "test": -1.0,
                "other/support": 0.0,
                "use": "additive bounded feature only; never filtering",
                "active": "1 if seed_norm(c) > 0 or structural_support(c) > 0; otherwise 0",
                "inactive_contribution": 0,
            },
        },
        "true_call_semantics": {
            "source": "ast.Call.func only",
            "name_call": "foo() -> basename foo",
            "attribute_call": "self.foo() or module.foo() -> basename foo with optional qualifier",
            "excluded": "arbitrary ast.Name and ast.Attribute occurrences outside ast.Call.func",
            "metadata_policy": "v1-only sidecar relation data; frozen RepoContext-v0 metadata.calls is unchanged",
        },
        "call_resolution": {
            "priority": [
                "same owner: exactly one direct formal method with matching basename",
                "same file: exactly one formal candidate with matching basename",
                "imported module: exactly one formal candidate in a deterministically resolved repository-local module",
                "otherwise unresolved and no edge",
            ],
            "ambiguous": "no edge",
            "repository_global_basename_fallback": False,
            "self_loops": False,
            "reverse_call": "exact inversion of accepted call edges; no separate resolver",
        },
        "import_module_resolution": {
            "accepted": "only deterministic repository-local Python module/package mappings",
            "rejected": ["ambiguous", "external", "dynamic", "unresolved"],
            "forward_reverse_diagnostics": "separately auditable",
            "ablation_feature": "single import_module feature",
            "gold_dependent_resolution": False,
        },
        "same_owner_semantics": {
            "edges": [
                "class to direct method candidates",
                "method to owning class",
                "method to sibling direct methods of the same owning class",
            ],
            "identity": "normalized file_path plus metadata.parent/formal symbol identity",
            "self_loops": False,
            "inheritance": False,
            "nested_ownership": False,
        },
        "same_file_semantics": {
            "edge": "candidates sharing exact normalized file_path",
            "out_degree": "number of other candidates in the same file",
            "self_loops": False,
            "implementation": "grouped aggregate preferred; all pairwise edges need not be materialized",
        },
        "normalization": {
            "seed_norm": "clip(hybrid_rrf_score / (2 / (60 + 1)), 0, 1)",
            "per_relation_support": "sum degree-normalized seed_norm mass over one-hop incoming evidence, then clip to [0, 1]",
            "structural_support": "sum of all five named relation supports divided by fixed denominator 5",
            "role_signal": "deterministic value in [-1, 1] from candidate path only",
            "role_gating": "multiply role_signal by active(c); inactive candidates receive zero role contribution",
            "prohibited": "direct addition of raw BM25, dense cosine, binary overlap, and graph scores",
        },
        "tie_breaking": [
            "final v1 score descending",
            "frozen Hybrid Stage-1 rank ascending, with missing rank treated as infinity",
            "candidate identity ascending",
        ],
        "complexity": {
            "stage_1": "unchanged frozen Hybrid cost",
            "relation_build": "O(C + M) expected with symbol/module/file maps, where C is candidate count and M is metadata mentions",
            "propagation": "O(K_seed + E_seed) for bounded one-hop seed edges",
            "same_file": "computed by grouped aggregate rather than materializing all pairwise edges",
        },
        "role_rules": {
            "test": "path segment test/tests/testing, filename test_*.py or *_test.py, or conftest.py",
            "other/support": "path segment bench/benchmark/benchmarks/doc/docs/documentation/example/examples/scripts/tools or fixed project-metadata filenames",
            "implementation": "all remaining paths",
        },
        "development_objective": {
            "primary_lexicographic": ["FileMRR@5", "FileHit@5", "FileRecall@5"],
            "secondary_complete_only": ["SymbolMRR@5", "SymbolHit@5", "SymbolRecall@5"],
            "single_scalar": False,
            "data": "Dev30 only",
        },
        "ablations": [
            {"id": "B0", "definition": "frozen Hybrid RRF only"},
            {"id": "V1-A", "definition": "Hybrid seed relevance plus role signal; structural support disabled"},
            {"id": "V1-B", "definition": "Hybrid seed relevance plus all structural propagation; role signal disabled"},
            {"id": "V1", "definition": "Hybrid seed relevance plus role signal and all structural propagation"},
            {"id": "V1-call", "definition": "V1 with direct call propagation disabled"},
            {"id": "V1-reverse-call", "definition": "V1 with reverse-call propagation disabled"},
            {"id": "V1-import", "definition": "V1 with import-module propagation disabled"},
            {"id": "V1-owner", "definition": "V1 with same-owner propagation disabled"},
            {"id": "V1-same-file", "definition": "V1 with same-file propagation disabled"},
        ],
        "ablation_semantics": {
            "selected_parameters": "all variants reuse the final full-V1 K_seed, lambda_struct, and lambda_role",
            "V1-A": "structural support is zero; selected K_seed and lambda_role are reused",
            "V1-B": "role contribution is zero; selected K_seed and lambda_struct are reused",
            "relation_ablations": "set only the named relation support to zero with denominator fixed at 5",
            "ablation_specific_retuning": False,
        },
        "phase7c_tuning_protocol": {
            "status": "frozen_before_results",
            "parameter_grid": {
                "K_seed": [10, 20],
                "lambda_struct": [0.25, 0.5],
                "lambda_role": [0.1, 0.2],
            },
            "maximum_parameter_configurations": 8,
            "fixed_grid_order": phase7c_grid(),
            "selection": "lexicographically maximize FileMRR@5, FileHit@5, FileRecall@5",
            "selection_ties": "then complete-only SymbolMRR@5, SymbolHit@5, SymbolRecall@5, then fixed grid order",
            "ablation_runs_after_selection": 9,
            "maximum_total_dev_evaluations": 17,
            "prohibited": [
                "task-by-task weight changes",
                "new parameter values after observing Dev results",
                "Test90 retrieval or performance inspection",
            ],
        },
        "risks_and_limitations": [
            "calls metadata is an unresolved identifier inventory rather than a precise call graph",
            "import resolution is conservative and incomplete for aliases, re-exports, and dynamic imports",
            "same-file and same-owner relations may spread relevance too broadly without degree normalization",
            "path roles can misclassify support-like runtime modules such as requests/help.py",
            "Dev30 is small and repository-limited; Test90 remains locked until the method is frozen",
            "the current AST chunker is Python-only and does not represent nested functions or a complete inheritance graph",
        ],
    }


def _taxonomy_markdown(records: list[dict[str, Any]]) -> str:
    lines = [
        "# Phase 7B Human Failure Taxonomy",
        "",
        "This is a human-auditable diagnostic taxonomy over Phase 7A evidence. Labels are hypotheses, not causal proof.",
        "Tasks may have multiple labels, and a retained diagnostic task may have no failure label.",
        "",
        "## Label Definitions",
        "",
    ]
    for label in sorted(FAILURE_LABELS):
        lines.append(f"- **{label}**: {LABEL_DEFINITIONS[label]}")
    lines.extend(["", "## Task Records", ""])
    for record in records:
        evidence = record["evidence"]
        labels = ", ".join(record["human_failure_labels"]) or "none"
        lines.extend(
            [
                f"### {record['instance_id']}",
                "",
                f"- Repo: `{record['repo']}`",
                f"- Diagnostic categories: {', '.join(evidence['diagnostic_categories'])}",
                f"- Human failure labels: {labels}",
                f"- Confidence: {record['confidence']}",
                f"- Gold file ranks: `{json.dumps(evidence['best_gold_file_rank_by_method'], sort_keys=True)}`",
                "- Evidence:",
            ]
        )
        lines.extend(f"  - {observation}" for observation in evidence["observations"])
        lines.extend([f"- Notes: {record['notes']}", ""])
    return "\n".join(lines).rstrip() + "\n"


def _design_markdown(
    spec: dict[str, Any],
    lexical: dict[str, Any],
    signal: dict[str, Any],
    role: dict[str, Any],
    relations: dict[str, Any],
) -> str:
    lines = [
        "# RepoContext-v1 Method Design Freeze",
        "",
        "Status: **design frozen, not implemented**. `implementation_semantics_status = frozen_before_phase7c`.",
        "These are pre-implementation clarifications, not result-driven tuning. Dataset v1, Gold, Baseline Suite v1, and Evaluation Protocol v0.1 remain frozen. Test90 was not accessed.",
        "",
        "## Problem Diagnosis",
        "",
    ]
    lines.extend(f"- {item}" for item in spec["problem_diagnosis"])
    lines.extend(
        [
            "",
            "## RepoContext-v0 Lexical Entanglement",
            "",
            f"- Frozen BM25 fields: `{', '.join(lexical['frozen_bm25']['indexed_fields'])}`.",
            f"- RepoContext-v0 internal BM25 fields: `{', '.join(lexical['repocontext_v0_internal_bm25']['indexed_fields'])}`.",
        ]
    )
    lines.extend(f"- {item}." for item in lexical["confirmed_entanglement"])
    lines.extend(["", "## Signal Scale Audit", "", _signal_markdown_table(signal)])
    lines.extend(
        [
            "",
            "The table reports recorded candidate occurrences. Type-prior effect is `pre_prior_score * (type_prior - 1)`. These are descriptive statistics only; no weights were tuned.",
            "",
            "## Candidate Role Audit",
            "",
            f"Across {role['top_false_positive_count']} RepoContext top-five false positives: `{json.dumps(role['counts'], sort_keys=True)}`.",
            "The classifier uses candidate paths only and never removes candidates.",
            "",
            "## Available Structural Relations",
            "",
        ]
    )
    for relation in relations["relations"]:
        lines.append(
            f"- **{relation['relation']}**: {relation['status']}; evidence: {relation['evidence']}; limitations: {relation['limitations']}."
        )
    lines.extend(
        [
            "",
            "## Two-Stage Architecture",
            "",
            "1. Stage 1 uses the frozen BM25 + CodeRankEmbed RRF baseline as lexical-semantic seed relevance.",
            "2. Stage 2 reranks the unchanged candidate universe with bounded one-hop structural support and a bounded path-only role signal.",
            "",
            f"Formal score: `{spec['stage_2']['score']}`.",
            "No final lambda values are selected in Phase 7B.",
            "",
            "## Pre-Implementation Semantics Lock",
            "",
            "- True call evidence comes only from `ast.Call.func`; arbitrary `ast.Name` and `ast.Attribute` occurrences do not create v1 call edges.",
            "- Call resolution priority is unique same-owner, unique same-file, then unique deterministically imported repository-local module; ambiguity produces no edge and there is no repository-global basename fallback.",
            "- `reverse_call` is exactly the inversion of accepted call edges and has no separate resolver.",
            "- Import-module edges require deterministic repository-local Python module/package resolution; ambiguous, external, dynamic, and unresolved imports create no edge.",
            "- Candidates absent from the frozen Hybrid union have `seed_norm = 0`; only the first `K_seed` Hybrid candidates propagate.",
            "- RepoContext-v0 `metadata.calls` remains unchanged; true-call evidence is v1-only sidecar data.",
            "",
            "## Structural Propagation",
            "",
            f"Per relation: `{spec['stage_2']['per_relation_formula']}`.",
            f"Combined support: `{spec['stage_2']['structural_formula']}`. The denominator is always 5, including ablations.",
            "",
        ]
    )
    relation_risks = {
        "call": "helps move from a caller/API seed to an implementation callee; name resolution is ambiguous; use conservative one-hop resolution and degree normalization",
        "reverse_call": "helps move from a helper seed back to an edited caller; popular helpers create noise; invert only accepted call edges and cap support",
        "import_module": "helps cross module boundaries; broad imports and re-exports are noisy; resolve repository-local modules only and normalize by degree",
        "same_owner": "helps connect class and method candidates; large classes can over-propagate; restrict to one owner group and normalize",
        "same_file": "helps localize sibling chunks in a relevant file; large files are noisy; aggregate by file without pairwise expansion and cap support",
    }
    for relation, direction in spec["stage_2"]["propagation_direction"].items():
        lines.append(f"- **{relation}** ({direction}): {relation_risks[relation]}.")
    lines.extend(
        [
            "",
            "## Candidate Role Signal",
            "",
            "- `implementation`: +1 feature value.",
            "- `test`: -1 feature value.",
            "- `other/support`: 0 feature value.",
            "- `active(c) = 1` only when seed or structural support is positive; otherwise role contribution is zero.",
            "- The feature is additive and bounded. Tests remain in the same candidate universe.",
            "",
            "## Normalization And Tie-Breaking",
            "",
        ]
    )
    lines.extend(f"- {key}: {value}." for key, value in spec["normalization"].items())
    lines.append("- Tie-break: " + "; then ".join(spec["tie_breaking"]) + ".")
    lines.extend(["", "## Ablation Matrix", ""])
    lines.extend(f"- **{item['id']}**: {item['definition']}." for item in spec["ablations"])
    lines.extend(
        [
            "- Every ablation reuses the selected full-V1 hyperparameters; ablation-specific retuning is prohibited.",
            "- A disabled relation contributes zero while the structural denominator remains 5.",
        ]
    )
    tuning = spec["phase7c_tuning_protocol"]
    lines.extend(
        [
            "",
            "## Phase 7C Tuning Protocol",
            "",
            f"- Frozen grid: `{json.dumps(tuning['parameter_grid'], sort_keys=True)}`.",
            f"- Maximum parameter configurations: {tuning['maximum_parameter_configurations']}.",
            f"- Fixed grid order: `{json.dumps(tuning['fixed_grid_order'], sort_keys=True)}`.",
            f"- Selection: {tuning['selection']}.",
            f"- Tie policy: {tuning['selection_ties']}.",
            f"- Maximum total Dev evaluations including ablations: {tuning['maximum_total_dev_evaluations']}.",
            "- No new parameter values may be introduced after Dev results are observed.",
            "",
            "## Development Objective",
            "",
            "Primary: FileMRR@5, then FileHit@5, then FileRecall@5. Secondary: complete-only SymbolMRR@5, SymbolHit@5, SymbolRecall@5. Metrics are not collapsed into one scalar.",
            "",
            "## Risks And Limitations",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in spec["risks_and_limitations"])
    return "\n".join(lines) + "\n"


def _signal_markdown_table(signal: dict[str, Any]) -> str:
    lines = [
        "| Group | Signal | Mean | Median | P25 | P75 | Max |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for group_name, group in signal["groups"].items():
        for signal_name, stats in group["statistics"].items():
            lines.append(
                f"| {group_name} | {signal_name} | {stats['mean']:.4f} | {stats['median']:.4f} | "
                f"{stats['p25']:.4f} | {stats['p75']:.4f} | {stats['max']:.4f} |"
            )
    return "\n".join(lines)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(main())
