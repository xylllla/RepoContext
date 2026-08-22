from __future__ import annotations

import argparse
import gc
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dense import DENSE_MODEL_ID, SentenceTransformerEmbeddingBackend  # noqa: E402
from repo_context.evaluation.evaluator import prepare_evaluation_case  # noqa: E402
from repo_context.evaluation.metrics import aggregate_evaluation_records  # noqa: E402
from repo_context.evaluation.phase7a import audit_dense_cache  # noqa: E402
from repo_context.evaluation.phase7c2 import (  # noqa: E402
    EXPECTED_COMPLETE_SYMBOL_TASK_COUNT,
    EXPECTED_DEV_TASK_COUNT,
    FROZEN_GRID,
    PRE_METRIC_TAG,
    FrozenStageOneRetriever,
    audit_shared_task_inputs,
    build_grid_result,
    build_rank_changes,
    build_selection_manifest,
    combine_dense_cache_audits,
    compare_rankings_to_frozen_hybrid,
    compare_repeat_result,
    evaluate_ranking,
    load_frozen_graph_signatures,
    load_frozen_hybrid_reference,
    load_phase7c2_dev30,
    primary_metric_delta,
    render_summary,
    restore_stage_one,
    select_grid_winner,
    serialize_stage_one,
    stage_one_fingerprint,
    validate_frozen_grid,
    verify_pre_metric_snapshot,
    write_phase7c2_artifacts,
)
from repo_context.hybrid import RRF_K, RRF_SOURCE_DEPTH, HybridRetriever  # noqa: E402
from repo_context.repocontext_v1 import RepoContextV1Retriever  # noqa: E402
from repo_context.structure_graph import build_structure_graph, graph_signature_sha256  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the frozen Phase 7C.2 Dev30 grid.")
    parser.add_argument("--dataset", default="data/dataset_v1/final/dev.jsonl")
    parser.add_argument("--output-dir", default="data/phase7c2")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--dense-cache-dir", default="data/cache/embeddings")
    parser.add_argument("--dense-batch-size", type=int, default=32)
    parser.add_argument("--dense-device", default="cpu")
    parser.add_argument("--dense-model-id", default=DENSE_MODEL_ID)
    parser.add_argument("--git-timeout", type=int, default=1800)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--graph-stats", default="data/phase7c1/graph_stats.jsonl")
    parser.add_argument("--hybrid-reference", default="data/phase7a/dev30_eval/hybrid_rrf.json")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.top_k != 5:
        raise ValueError("Phase 7C.2 metrics are frozen at top-k=5.")
    validate_frozen_grid(FROZEN_GRID)
    instances = load_phase7c2_dev30(args.dataset)
    preflight = verify_pre_metric_snapshot(
        design_path="data/phase7b/repocontext_v1_design.md",
        spec_path="data/phase7b/repocontext_v1_spec.json",
        evidence_path="data/phase7b/phase7a_evidence_manifest.json",
        graph_stats_path=args.graph_stats,
    )
    frozen_signatures = load_frozen_graph_signatures(args.graph_stats)
    frozen_hybrid = load_frozen_hybrid_reference(args.hybrid_reference)
    frozen_hybrid_by_id = {
        task["instance_id"]: task
        for task in frozen_hybrid["tasks"]
    }

    backend = SentenceTransformerEmbeddingBackend(
        model_id=args.dense_model_id,
        device=args.dense_device,
    )
    cache_audits = []
    print("Pre-metric Dense cache audit: 0/30", flush=True)
    for number, instance in enumerate(instances, start=1):
        case = prepare_evaluation_case(
            instance,
            cache_dir=args.cache_dir,
            git_timeout=args.git_timeout,
        )
        cache_audits.append(audit_dense_cache([case], backend, args.dense_cache_dir))
        print(f"Pre-metric Dense cache audit: {number}/30 {instance.instance_id}", flush=True)
        del case
        gc.collect()
    dense_audit = combine_dense_cache_audits(cache_audits)
    if (
        not dense_audit.ok
        or dense_audit.dense_cache_valid_tasks != EXPECTED_DEV_TASK_COUNT
        or dense_audit.fingerprint_mismatch_instance_ids
    ):
        raise RuntimeError(f"Dense cache preflight failed: {dense_audit.to_dict()}")

    records_by_config: dict[str, list[dict[str, Any]]] = {
        config.config_id: [] for config in FROZEN_GRID
    }
    hybrid_records: list[dict[str, Any]] = []
    serialized_stage_one: dict[str, list[dict[str, Any]]] = {}
    graph_records: list[dict[str, Any]] = []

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

        b0_retriever = RepoContextV1Retriever(
            case.index,
            parameters=FROZEN_GRID[0].parameters,
            variant="B0",
            graph=graph,
            stage_one=FrozenStageOneRetriever(stage_one),
        )
        b0_results = b0_retriever.rerank_stage_one(stage_one, top_k=args.top_k)
        b0_record = evaluate_ranking(
            case,
            b0_results,
            graph_signature=graph_signature,
            stage_one_reference=stage_one_reference,
            config=None,
        )
        frozen_task = frozen_hybrid_by_id[instance.instance_id]
        observed_ids = [
            (item["file"], item["symbol"], item["chunk_type"], item["start_line"], item["end_line"])
            for item in b0_record["retrieved"]
        ]
        frozen_ids = [
            (item["file"], item["symbol"], item["chunk_type"], item["start_line"], item["end_line"])
            for item in frozen_task["retrieved"]
        ]
        if observed_ids != frozen_ids:
            raise RuntimeError(f"Frozen Hybrid top-5 regression for {instance.instance_id}")
        hybrid_records.append(b0_record)

        for config in FROZEN_GRID:
            retriever = RepoContextV1Retriever(
                case.index,
                parameters=config.parameters,
                variant="V1",
                graph=graph,
                stage_one=FrozenStageOneRetriever(stage_one),
            )
            results = retriever.rerank_stage_one(stage_one, top_k=args.top_k)
            records_by_config[config.config_id].append(
                evaluate_ranking(
                    case,
                    results,
                    graph_signature=graph_signature,
                    stage_one_reference=stage_one_reference,
                    config=config,
                )
            )
        print(
            f"Grid pass: {number}/30 {instance.instance_id} "
            f"stage1={len(stage_one)} graph={graph_signature[:12]}",
            flush=True,
        )
        del hybrid, graph, case, stage_one
        gc.collect()

    grid_results = [
        build_grid_result(config, records_by_config[config.config_id])
        for config in FROZEN_GRID
    ]
    stage_one_audit = audit_shared_task_inputs(grid_results)
    if stage_one_audit["status"] != "PASS":
        raise RuntimeError(f"Frozen Stage-1/graph reuse failed: {stage_one_audit}")
    graph_audit = {
        "status": "PASS",
        "matching_signature_count": sum(
            record["matches_frozen_phase7c1"] for record in graph_records
        ),
        "task_count": len(graph_records),
        "mismatches": [],
        "records": graph_records,
    }
    hybrid_reference = {
        "method_id": "hybrid_rrf",
        "rrf_k": RRF_K,
        "source_depth": RRF_SOURCE_DEPTH,
        "complete_symbol_denominator": EXPECTED_COMPLETE_SYMBOL_TASK_COUNT,
        "aggregate": aggregate_evaluation_records(hybrid_records),
        "tasks": hybrid_records,
    }
    hybrid_audit = compare_rankings_to_frozen_hybrid(hybrid_records, frozen_hybrid)
    if hybrid_audit["status"] != "PASS":
        raise RuntimeError(f"Frozen Hybrid regression: {hybrid_audit}")

    selection = select_grid_winner(grid_results)
    selected = next(
        result
        for result in grid_results
        if result["config_id"] == selection["selected_configuration_id"]
    )
    non_selected = next(
        result for result in grid_results if result["config_id"] != selected["config_id"]
    )

    repeat_records: dict[str, list[dict[str, Any]]] = {
        selected["config_id"]: [],
        non_selected["config_id"]: [],
    }
    config_by_id = {config.config_id: config for config in FROZEN_GRID}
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
        original_reference = records_by_config[selected["config_id"]][number - 1][
            "stage_one_reference"
        ]
        if fingerprint != original_reference["stage_one_fingerprint_sha256"]:
            raise RuntimeError(f"Repeat Stage-1 fingerprint mismatch for {instance.instance_id}")
        stage_one_reference = dict(original_reference)
        stage_one_reference["repeat_reused_serialized_stage_one"] = True
        for config_id in repeat_records:
            config = config_by_id[config_id]
            retriever = RepoContextV1Retriever(
                case.index,
                parameters=config.parameters,
                variant="V1",
                graph=graph,
                stage_one=FrozenStageOneRetriever(stage_one),
            )
            results = retriever.rerank_stage_one(stage_one, top_k=args.top_k)
            repeat_records[config_id].append(
                evaluate_ranking(
                    case,
                    results,
                    graph_signature=graph_signature,
                    stage_one_reference=stage_one_reference,
                    config=config,
                )
            )
        print(f"Repeat pass: {number}/30 {instance.instance_id}", flush=True)
        del graph, case, stage_one
        gc.collect()

    repeat_results = {
        config_id: build_grid_result(config_by_id[config_id], records)
        for config_id, records in repeat_records.items()
    }
    selected_repeat = compare_repeat_result(selected, repeat_results[selected["config_id"]])
    non_selected_repeat = compare_repeat_result(
        non_selected,
        repeat_results[non_selected["config_id"]],
    )
    reproducibility = {
        "status": "PASS"
        if selected_repeat["status"] == "PASS"
        and non_selected_repeat["status"] == "PASS"
        else "FAIL",
        "selected_configuration_id": selected["config_id"],
        "selected_repeat": selected_repeat,
        "non_selected_configuration_id": non_selected["config_id"],
        "non_selected_repeat": non_selected_repeat,
        "selected_configuration_unchanged": True,
        "stage_one_reused": True,
        "graph_signature_reverified": True,
    }
    if reproducibility["status"] != "PASS":
        raise RuntimeError(f"Phase 7C.2 reproducibility failed: {reproducibility}")

    rank_changes = build_rank_changes(selected, hybrid_reference)
    deltas = primary_metric_delta(selected, hybrid_reference)
    selection_manifest = build_selection_manifest(
        grid_results=grid_results,
        selection=selection,
        preflight=preflight,
        stage_one_audit=stage_one_audit,
        graph_audit=graph_audit,
        hybrid_audit=hybrid_audit,
        reproducibility=reproducibility,
    )
    summary = render_summary(
        grid_results=grid_results,
        selected=selected,
        hybrid_reference=hybrid_reference,
        selection=selection,
        rank_changes=rank_changes,
        deltas=deltas,
        reproducibility=reproducibility,
    )
    artifacts = write_phase7c2_artifacts(
        output_dir=args.output_dir,
        grid_results=grid_results,
        selection_manifest=selection_manifest,
        rank_changes=rank_changes,
        summary=summary,
        hybrid_reference=hybrid_reference,
        dense_cache_audit=dense_audit.to_dict(),
    )
    for name, path in artifacts.items():
        print(f"{name}: {path}")
    print(f"selected_configuration={selected['config_id']} {selected['parameters']}")
    print(f"complete_symbol_denominator={EXPECTED_COMPLETE_SYMBOL_TASK_COUNT}")
    print(f"pre_metric_tag={PRE_METRIC_TAG}")
    print("test90_accessed=false")
    print("ablations_executed=false")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
