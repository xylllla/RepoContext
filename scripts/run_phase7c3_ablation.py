from __future__ import annotations

import argparse
import gc
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dense import DENSE_MODEL_ID, SentenceTransformerEmbeddingBackend  # noqa: E402
from repo_context.evaluation.evaluator import prepare_evaluation_case  # noqa: E402
from repo_context.evaluation.phase7a import audit_dense_cache  # noqa: E402
from repo_context.evaluation.phase7c2 import (  # noqa: E402
    EXPECTED_COMPLETE_SYMBOL_TASK_COUNT,
    EXPECTED_DEV_TASK_COUNT,
    FrozenStageOneRetriever,
    combine_dense_cache_audits,
    load_frozen_graph_signatures,
    load_frozen_hybrid_reference,
    restore_stage_one,
    serialize_stage_one,
    stage_one_fingerprint,
)
from repo_context.evaluation.phase7c3 import (  # noqa: E402
    FROZEN_VARIANTS,
    PRE_ABLATION_TAG,
    SELECTED_PARAMETERS,
    aggregate_relation_exposure,
    audit_shared_variant_inputs,
    build_ablation_manifest,
    build_component_comparison,
    build_difficulty_slices,
    build_per_task_ablation_deltas,
    build_relation_contribution_summary,
    build_variant_result,
    compare_repeat_result,
    compare_variant_to_reference,
    evaluate_variant_ranking,
    load_frozen_g8_reference,
    load_phase7c3_dev30,
    measure_relation_exposure,
    render_summary,
    validate_frozen_variants,
    verify_pre_ablation_snapshot,
    write_phase7c3_artifacts,
)
from repo_context.hybrid import RRF_K, RRF_SOURCE_DEPTH, HybridRetriever  # noqa: E402
from repo_context.repocontext_v1 import RepoContextV1Retriever  # noqa: E402
from repo_context.retrievers import candidate_identity  # noqa: E402
from repo_context.structure_graph import build_structure_graph, graph_signature_sha256  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the frozen Phase 7C.3 Dev30 ablation.")
    parser.add_argument("--dataset", default="data/dataset_v1/final/dev.jsonl")
    parser.add_argument("--output-dir", default="data/phase7c3")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--dense-cache-dir", default="data/cache/embeddings")
    parser.add_argument("--dense-batch-size", type=int, default=32)
    parser.add_argument("--dense-device", default="cpu")
    parser.add_argument("--dense-model-id", default=DENSE_MODEL_ID)
    parser.add_argument("--git-timeout", type=int, default=1800)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--graph-stats", default="data/phase7c1/graph_stats.jsonl")
    parser.add_argument("--hybrid-reference", default="data/phase7a/dev30_eval/hybrid_rrf.json")
    parser.add_argument("--selection-manifest", default="data/phase7c2/selection_manifest.json")
    parser.add_argument("--grid-results", default="data/phase7c2/grid_results.json")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.top_k != 5:
        raise ValueError("Phase 7C.3 metrics are frozen at top-k=5.")
    validate_frozen_variants(FROZEN_VARIANTS)
    instances = load_phase7c3_dev30(args.dataset)
    preflight = verify_pre_ablation_snapshot(
        selection_manifest_path=args.selection_manifest,
        grid_results_path=args.grid_results,
        design_path="data/phase7b/repocontext_v1_design.md",
        spec_path="data/phase7b/repocontext_v1_spec.json",
        evidence_path="data/phase7b/phase7a_evidence_manifest.json",
        graph_stats_path=args.graph_stats,
    )
    frozen_signatures = load_frozen_graph_signatures(args.graph_stats)
    frozen_hybrid = load_frozen_hybrid_reference(args.hybrid_reference)
    frozen_g8 = load_frozen_g8_reference(args.grid_results)
    frozen_hybrid_by_id = {task["instance_id"]: task for task in frozen_hybrid["tasks"]}
    frozen_g8_by_id = {task["instance_id"]: task for task in frozen_g8["tasks"]}

    backend = SentenceTransformerEmbeddingBackend(
        model_id=args.dense_model_id,
        device=args.dense_device,
    )
    cache_audits = []
    print("Pre-ablation Dense cache audit: 0/30", flush=True)
    for number, instance in enumerate(instances, start=1):
        case = prepare_evaluation_case(
            instance,
            cache_dir=args.cache_dir,
            git_timeout=args.git_timeout,
        )
        cache_audits.append(audit_dense_cache([case], backend, args.dense_cache_dir))
        print(f"Pre-ablation Dense cache audit: {number}/30 {instance.instance_id}", flush=True)
        del case
        gc.collect()
    dense_audit = combine_dense_cache_audits(cache_audits)
    if (
        not dense_audit.ok
        or dense_audit.dense_cache_valid_tasks != EXPECTED_DEV_TASK_COUNT
        or dense_audit.fingerprint_mismatch_instance_ids
    ):
        raise RuntimeError(f"Dense cache preflight failed: {dense_audit.to_dict()}")

    records_by_variant: dict[str, list[dict[str, Any]]] = {
        item.variant: [] for item in FROZEN_VARIANTS
    }
    serialized_stage_one: dict[str, list[dict[str, Any]]] = {}
    graph_records: list[dict[str, Any]] = []
    exposure_measurements: list[dict[str, Any]] = []

    for number, instance in enumerate(instances, start=1):
        case = prepare_evaluation_case(
            instance,
            cache_dir=args.cache_dir,
            git_timeout=args.git_timeout,
        )
        graph = build_structure_graph(case.index)
        graph_signature = graph_signature_sha256(graph)
        expected_signature = frozen_signatures[instance.instance_id]
        if graph_signature != expected_signature:
            raise RuntimeError(
                f"Graph signature mismatch for {instance.instance_id}: "
                f"{graph_signature} != {expected_signature}"
            )
        graph_records.append(
            {
                "instance_id": instance.instance_id,
                "graph_signature_sha256": graph_signature,
                "matches_frozen_phase7c1": True,
                "graph_build_count": 1,
            }
        )

        hybrid = HybridRetriever(
            case.index,
            dense_backend=backend,
            candidate_fingerprint=case.candidate_fingerprint,
            dense_cache_dir=args.dense_cache_dir,
            dense_batch_size=args.dense_batch_size,
            dense_device=args.dense_device,
            dense_model_id=args.dense_model_id,
            rrf_k=RRF_K,
            source_depth=RRF_SOURCE_DEPTH,
        )
        stage_one = hybrid.retrieve(instance.query, top_k=len(case.index.chunks))
        if hybrid.last_diagnostics.get("dense_diagnostics", {}).get("cache_hit") is not True:
            raise RuntimeError(f"Dense cache miss during Stage-1 for {instance.instance_id}")
        fingerprint = stage_one_fingerprint(stage_one)
        serialized_stage_one[instance.instance_id] = serialize_stage_one(stage_one)
        stage_one_reference = {
            "method_id": "hybrid_rrf",
            "rrf_k": RRF_K,
            "source_depth": RRF_SOURCE_DEPTH,
            "candidate_fingerprint": case.candidate_fingerprint,
            "stage_one_fingerprint_sha256": fingerprint,
            "stage_one_union_count": len(stage_one),
            "stage_one_build_count": 1,
            "dense_cache_hit": True,
            "frozen_phase7a_reference": args.hybrid_reference,
        }
        exposure_measurements.append(
            {
                "instance_id": instance.instance_id,
                "relations": measure_relation_exposure(
                    graph,
                    stage_one,
                    k_seed=SELECTED_PARAMETERS.k_seed,
                ),
            }
        )

        task_records: dict[str, dict[str, Any]] = {}
        for variant in FROZEN_VARIANTS:
            retriever = RepoContextV1Retriever(
                case.index,
                parameters=variant.parameters,
                variant=variant.variant,
                graph=graph,
                stage_one=FrozenStageOneRetriever(stage_one),
            )
            results = retriever.rerank_stage_one(stage_one, top_k=args.top_k)
            record = evaluate_variant_ranking(
                case,
                results,
                graph_signature=graph_signature,
                stage_one_reference=stage_one_reference,
                variant=variant,
            )
            records_by_variant[variant.variant].append(record)
            task_records[variant.variant] = record

        if _identities(task_records["B0"]) != _identities(
            frozen_hybrid_by_id[instance.instance_id]
        ):
            raise RuntimeError(f"Frozen Hybrid top-5 regression for {instance.instance_id}")
        if _identities(task_records["V1"]) != _identities(frozen_g8_by_id[instance.instance_id]):
            raise RuntimeError(f"Frozen G8/V1 top-5 regression for {instance.instance_id}")
        print(
            f"Ablation pass: {number}/30 {instance.instance_id} "
            f"stage1={len(stage_one)} graph={graph_signature[:12]}",
            flush=True,
        )
        del hybrid, graph, case, stage_one, task_records
        gc.collect()

    variant_results = [
        build_variant_result(item, records_by_variant[item.variant])
        for item in FROZEN_VARIANTS
    ]
    by_variant = {result["variant"]: result for result in variant_results}
    shared_input_audit = audit_shared_variant_inputs(variant_results)
    if shared_input_audit["status"] != "PASS":
        raise RuntimeError(f"Shared Stage-1/graph/candidate reuse failed: {shared_input_audit}")
    graph_audit = {
        "status": "PASS",
        "matching_signature_count": len(graph_records),
        "task_count": len(graph_records),
        "mismatches": [],
        "records": graph_records,
    }
    b0_audit = compare_variant_to_reference(by_variant["B0"], frozen_hybrid)
    if b0_audit["status"] != "PASS":
        raise RuntimeError(f"Frozen Hybrid reproduction failed: {b0_audit}")
    v1_audit = compare_variant_to_reference(by_variant["V1"], frozen_g8)
    if v1_audit["status"] != "PASS":
        raise RuntimeError(f"Frozen G8/V1 reproduction failed: {v1_audit}")

    component_comparison = build_component_comparison(variant_results)
    relation_contributions = build_relation_contribution_summary(variant_results)
    per_task_deltas = build_per_task_ablation_deltas(variant_results)
    relation_exposure = aggregate_relation_exposure(exposure_measurements)
    difficulty_slices = build_difficulty_slices(variant_results)

    repeat_variants = ("V1", "V1-import", "V1-call")
    variants_by_name = {item.variant: item for item in FROZEN_VARIANTS}
    repeat_records: dict[str, list[dict[str, Any]]] = {
        variant: [] for variant in repeat_variants
    }
    for number, instance in enumerate(instances, start=1):
        case = prepare_evaluation_case(
            instance,
            cache_dir=args.cache_dir,
            git_timeout=args.git_timeout,
        )
        graph = build_structure_graph(case.index)
        graph_signature = graph_signature_sha256(graph)
        if graph_signature != frozen_signatures[instance.instance_id]:
            raise RuntimeError(f"Repeat graph signature mismatch for {instance.instance_id}")
        stage_one = restore_stage_one(serialized_stage_one[instance.instance_id], case)
        fingerprint = stage_one_fingerprint(stage_one)
        original_reference = records_by_variant["V1"][number - 1]["stage_one_reference"]
        if fingerprint != original_reference["stage_one_fingerprint_sha256"]:
            raise RuntimeError(f"Repeat Stage-1 fingerprint mismatch for {instance.instance_id}")
        stage_one_reference = dict(original_reference)
        stage_one_reference["repeat_reused_serialized_stage_one"] = True
        for variant_name in repeat_variants:
            variant = variants_by_name[variant_name]
            retriever = RepoContextV1Retriever(
                case.index,
                parameters=variant.parameters,
                variant=variant.variant,
                graph=graph,
                stage_one=FrozenStageOneRetriever(stage_one),
            )
            results = retriever.rerank_stage_one(stage_one, top_k=args.top_k)
            repeat_records[variant_name].append(
                evaluate_variant_ranking(
                    case,
                    results,
                    graph_signature=graph_signature,
                    stage_one_reference=stage_one_reference,
                    variant=variant,
                )
            )
        print(f"Repeat pass: {number}/30 {instance.instance_id}", flush=True)
        del graph, case, stage_one
        gc.collect()

    repeat_results = {
        variant: build_variant_result(variants_by_name[variant], records)
        for variant, records in repeat_records.items()
    }
    repeat_audits = {
        variant: compare_repeat_result(by_variant[variant], repeat_results[variant])
        for variant in repeat_variants
    }
    reproducibility = {
        "status": (
            "PASS"
            if all(audit["status"] == "PASS" for audit in repeat_audits.values())
            else "FAIL"
        ),
        "repeated_variants": list(repeat_variants),
        "variant_results": repeat_audits,
        "stage_one_reused": True,
        "graph_signatures_reverified": True,
    }
    if reproducibility["status"] != "PASS":
        raise RuntimeError(f"Phase 7C.3 reproducibility failed: {reproducibility}")

    manifest = build_ablation_manifest(
        preflight=preflight,
        shared_input_audit=shared_input_audit,
        graph_audit=graph_audit,
        b0_audit=b0_audit,
        v1_audit=v1_audit,
        reproducibility=reproducibility,
    )
    summary = render_summary(
        results=variant_results,
        component_comparison=component_comparison,
        relation_contributions=relation_contributions,
        per_task_deltas=per_task_deltas,
        reproducibility=reproducibility,
    )
    artifacts = write_phase7c3_artifacts(
        output_dir=args.output_dir,
        results=variant_results,
        manifest=manifest,
        component_comparison=component_comparison,
        relation_contributions=relation_contributions,
        per_task_deltas=per_task_deltas,
        relation_exposure=relation_exposure,
        difficulty_slices=difficulty_slices,
        dense_cache_audit=dense_audit.to_dict(),
        summary=summary,
    )
    for name, path in artifacts.items():
        print(f"{name}: {path}")
    print(f"variant_count={len(FROZEN_VARIANTS)}")
    print(f"complete_symbol_denominator={EXPECTED_COMPLETE_SYMBOL_TASK_COUNT}")
    print(f"selected_parameters={SELECTED_PARAMETERS.to_dict()}")
    print(f"pre_ablation_tag={PRE_ABLATION_TAG}")
    print("test90_accessed=false")
    print("ablation_specific_retuning=false")
    print("method_semantics_modified=false")
    print("v2_designed=false")
    return 0


def _identities(task: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [
        (
            item["file"],
            item["symbol"],
            item["chunk_type"],
            int(item["start_line"]),
            int(item["end_line"]),
        )
        for item in task["retrieved"]
    ]


if __name__ == "__main__":
    raise SystemExit(main())
