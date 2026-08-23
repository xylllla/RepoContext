from __future__ import annotations

import argparse
import gc
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.repository import prepare_repository  # noqa: E402
from repo_context.evaluation.metrics import candidate_fingerprint  # noqa: E402
from repo_context.evaluation.phase8a import (  # noqa: E402
    EXPECTED_TEST_PATH,
    EXPECTED_TEST_TASK_COUNT,
    FINAL_METHOD_FINGERPRINT,
    ReadinessTask,
    assert_no_performance_fields,
    audit_dense_cache_entry,
    build_candidate_summary,
    build_gpu_workload_estimate,
    build_graph_summary,
    build_membership_audit,
    build_parse_summary,
    build_readiness_manifest,
    cuda_is_available,
    determine_readiness_status,
    load_cache_catalog,
    load_repository_projection,
    load_test90_execution_tasks,
    parse_failure_records,
    summarize_dense_cache,
    verify_final_freeze,
    write_phase8a_artifacts,
)
from repo_context.index import RepoIndex  # noqa: E402
from repo_context.structure_graph import (  # noqa: E402
    FORMAL_CHUNK_TYPES,
    STRUCTURAL_RELATIONS,
    build_structure_graph,
    graph_signature_sha256,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run locked Test90 execution-readiness audits without retrieval."
    )
    parser.add_argument("--test", default=EXPECTED_TEST_PATH)
    parser.add_argument("--dev", default="data/dataset_v1/final/dev.jsonl")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--dense-cache-dir", default="data/cache/embeddings")
    parser.add_argument("--output-dir", default="data/phase8a")
    parser.add_argument("--git-timeout", type=int, default=1800)
    return parser


def main() -> int:
    args = build_parser().parse_args()

    # This gate runs before the first Phase 8A Test90 readiness access.
    freeze = verify_final_freeze()
    print("Final freeze verification: PASS", flush=True)
    print(f"final_method_fingerprint={FINAL_METHOD_FINGERPRINT}", flush=True)

    tasks = load_test90_execution_tasks(args.test)
    dev_repositories = load_repository_projection(args.dev)
    membership = build_membership_audit(tasks, dev_repositories)
    if len(tasks) != EXPECTED_TEST_TASK_COUNT or not membership["repo_disjoint"]:
        raise RuntimeError(f"Test90 membership audit failed: {membership}")
    print(
        f"Test90 readiness access opened: tasks={len(tasks)} "
        f"repos={membership['test_repository_count']} repo_disjoint=true",
        flush=True,
    )

    sample_indices = {0, len(tasks) // 2, len(tasks) - 1}
    cache_catalog = load_cache_catalog(args.dense_cache_dir)
    candidate_inventory: list[dict] = []
    graph_rows: list[dict] = []
    parse_records: list[dict] = []
    dense_records: list[dict] = []
    classifications: list[dict] = []
    checkout_failures: list[dict] = []
    total_formal_candidates = 0

    for index_number, task in enumerate(tasks):
        number = index_number + 1
        prepared = prepare_repository(
            task.repo,
            task.base_commit,
            cache_dir=args.cache_dir,
            timeout=args.git_timeout,
        )
        if not prepared.ok or prepared.path is None:
            reason = {
                "instance_id": task.instance_id,
                "repo": task.repo,
                "base_commit": task.base_commit,
                "status": prepared.status,
                "reason": prepared.reason,
            }
            checkout_failures.append(reason)
            candidate_inventory.append(
                {
                    "instance_id": task.instance_id,
                    "repo": task.repo,
                    "base_commit": task.base_commit,
                    "repository_ready": False,
                    "checkout_status": prepared.status,
                    "head": prepared.head,
                    "index_ready": False,
                    "candidate_count": None,
                    "candidate_fingerprint": None,
                    "candidate_text_lengths_chars": [],
                    "deterministic_repeat_checked": False,
                    "deterministic_repeat_match": None,
                }
            )
            graph_rows.append(_failed_graph_row(task, "repository_not_ready"))
            dense_records.append(_failed_dense_row(task, "repository_not_ready"))
            classifications.append(_failed_classification(task, "repository_not_ready"))
            print(
                f"{number:02d}/90 {task.instance_id} BLOCKED {prepared.status}",
                flush=True,
            )
            continue

        try:
            repo_index = RepoIndex.build(prepared.path)
        except Exception as exc:
            reason = {
                "instance_id": task.instance_id,
                "repo": task.repo,
                "base_commit": task.base_commit,
                "status": "index_failed",
                "reason": f"{type(exc).__name__}: {exc}",
            }
            checkout_failures.append(reason)
            candidate_inventory.append(
                {
                    "instance_id": task.instance_id,
                    "repo": task.repo,
                    "base_commit": task.base_commit,
                    "repository_ready": True,
                    "checkout_status": prepared.status,
                    "head": prepared.head,
                    "index_ready": False,
                    "candidate_count": None,
                    "candidate_fingerprint": None,
                    "candidate_text_lengths_chars": [],
                    "deterministic_repeat_checked": False,
                    "deterministic_repeat_match": None,
                }
            )
            graph_rows.append(_failed_graph_row(task, "index_failed"))
            dense_records.append(_failed_dense_row(task, "index_failed"))
            classifications.append(_failed_classification(task, "index_failed"))
            print(f"{number:02d}/90 {task.instance_id} BLOCKED index_failed", flush=True)
            continue

        fingerprint = candidate_fingerprint(repo_index.chunks)
        repeat_checked = index_number in sample_indices
        repeat_match = None
        if repeat_checked:
            repeated_index = RepoIndex.build(prepared.path)
            repeat_match = (
                candidate_fingerprint(repeated_index.chunks) == fingerprint
                and [
                    (chunk.file_path, chunk.symbol, chunk.chunk_type, chunk.start_line, chunk.end_line)
                    for chunk in repeated_index.chunks
                ]
                == [
                    (chunk.file_path, chunk.symbol, chunk.chunk_type, chunk.start_line, chunk.end_line)
                    for chunk in repo_index.chunks
                ]
            )
            del repeated_index

        candidate_row = {
            "instance_id": task.instance_id,
            "repo": task.repo,
            "base_commit": task.base_commit,
            "repository_ready": True,
            "checkout_status": prepared.status,
            "head": prepared.head,
            "index_ready": True,
            "candidate_count": len(repo_index.chunks),
            "candidate_fingerprint": fingerprint,
            "candidate_text_lengths_chars": [len(chunk.text) for chunk in repo_index.chunks],
            "deterministic_repeat_checked": repeat_checked,
            "deterministic_repeat_match": repeat_match,
        }
        assert_no_performance_fields(candidate_row)
        candidate_inventory.append(candidate_row)
        total_formal_candidates += sum(
            chunk.chunk_type in FORMAL_CHUNK_TYPES for chunk in repo_index.chunks
        )

        try:
            graph = build_structure_graph(repo_index)
            signature = graph_signature_sha256(graph)
            validation = graph.validate()
            call_edges = set(graph.iter_edges("call"))
            reverse_edges = set(graph.iter_edges("reverse_call"))
            exact_inverse = reverse_edges == {
                (target, source) for source, target in call_edges
            }
            graph_repeat_match = None
            if repeat_checked:
                repeated_graph = build_structure_graph(repo_index)
                graph_repeat_match = graph_signature_sha256(repeated_graph) == signature
                del repeated_graph
            graph_ready = (
                len(graph.nodes) == len(repo_index.chunks)
                and validation.invalid_edge_count == 0
                and validation.self_loop_count == 0
                and exact_inverse
                and validation.ok
                and (graph_repeat_match is not False)
            )
            graph_row = {
                "instance_id": task.instance_id,
                "repo": task.repo,
                "base_commit": task.base_commit,
                "graph_ready": graph_ready,
                "graph_signature_sha256": signature,
                "node_count": len(graph.nodes),
                "candidate_count": len(repo_index.chunks),
                "edge_counts": {
                    relation: graph.edge_count(relation)
                    for relation in STRUCTURAL_RELATIONS
                },
                "parse_failure_count": len(graph.parse_failures),
                "invalid_edge_count": validation.invalid_edge_count,
                "self_loop_count": validation.self_loop_count,
                "reverse_call_exact_inverse": exact_inverse,
                "deterministic_repeat_checked": repeat_checked,
                "deterministic_repeat_match": graph_repeat_match,
                "error": None,
            }
            parse_records.extend(parse_failure_records(task, repo_index, graph))
            del call_edges, reverse_edges, graph
        except Exception as exc:
            graph_row = _failed_graph_row(
                task,
                f"{type(exc).__name__}: {exc}",
                candidate_count=len(repo_index.chunks),
            )
        assert_no_performance_fields(graph_row)
        graph_rows.append(graph_row)

        dense_record, classification = audit_dense_cache_entry(
            task,
            repo_index,
            fingerprint,
            cache_dir=args.dense_cache_dir,
            cache_catalog=cache_catalog,
        )
        dense_records.append(dense_record)
        classifications.append(classification)
        print(
            f"{number:02d}/90 {task.instance_id} "
            f"candidates={len(repo_index.chunks)} graph={graph_row['graph_ready']} "
            f"cache={dense_record['miss_classification']}",
            flush=True,
        )
        del repo_index
        gc.collect()

    candidate_summary = build_candidate_summary(candidate_inventory)
    graph_summary = build_graph_summary(graph_rows)
    parse_summary = build_parse_summary(
        parse_records,
        total_candidates=candidate_summary["candidate_total"],
        total_formal_candidates=total_formal_candidates,
    )
    dense_summary = summarize_dense_cache(dense_records, classifications)
    miss_records = [item for item in classifications if item["classification"] != "VALID_EXACT_CACHE"]
    miss_payload = {
        "phase": "8A",
        "classification_definitions": {
            "A": "ordinary missing cache",
            "B": "audited cross-platform symlink representation mismatch",
            "C": "true unexplained candidate fingerprint or cache mismatch",
        },
        "classification_counts": dict(
            sorted(Counter(item["classification"] for item in miss_records).items())
        ),
        "affected_cross_platform_instance_ids": [
            item["instance_id"]
            for item in miss_records
            if item["classification"] == "B_AUDITED_CROSS_PLATFORM_SYMLINK_MISMATCH"
        ],
        "unexplained_mismatch_instance_ids": [
            item["instance_id"]
            for item in miss_records
            if item["classification"] == "C_UNEXPLAINED_FINGERPRINT_OR_CACHE_MISMATCH"
        ],
        "records": miss_records,
        "cache_written": False,
        "encoding_performed": False,
    }
    cuda_available = cuda_is_available()
    workload = build_gpu_workload_estimate(
        classifications,
        candidate_inventory,
        cuda_available=cuda_available,
    )
    status, status_reasons = determine_readiness_status(
        test_task_count=len(tasks),
        checkout_ready_count=candidate_summary["ready_task_count"],
        graph_ready_count=graph_summary["graph_ready_count"],
        formal_structure_loss_count=parse_summary[
            "formal_candidate_structural_loss_count"
        ],
        dense_valid_count=dense_summary["valid_cache_count"],
        classifications=classifications,
        rows_to_encode=workload["rows_requiring_new_encoding"],
        cuda_available=cuda_available,
    )
    manifest = build_readiness_manifest(
        freeze=freeze,
        membership=membership,
        candidate_summary=candidate_summary,
        graph_summary=graph_summary,
        parse_summary=parse_summary,
        dense_summary=dense_summary,
        workload=workload,
        checkout_failures=checkout_failures,
        status=status,
        status_reasons=status_reasons,
    )
    artifacts = write_phase8a_artifacts(
        args.output_dir,
        manifest=manifest,
        candidate_inventory=candidate_inventory,
        graph_readiness=graph_rows,
        dense_cache_audit=dense_summary,
        cache_miss_classification=miss_payload,
        gpu_workload_estimate=workload,
    )
    for name, path in artifacts.items():
        print(f"{name}: {path}")
    print(f"status={status}")
    print(f"checkout_ready={candidate_summary['ready_task_count']}/90")
    print(f"graph_ready={graph_summary['graph_ready_count']}/90")
    print(f"dense_cache_valid={dense_summary['valid_cache_count']}/90")
    print(f"rows_requiring_new_encoding={workload['rows_requiring_new_encoding']}")
    print("test90_accessed=true")
    print("test90_metrics_computed=false")
    print("test90_gold_ranks_computed=false")
    print("retrieval_ranking_executed=false")
    return 0


def _failed_graph_row(
    task: ReadinessTask,
    error: str,
    *,
    candidate_count: int | None = None,
) -> dict:
    return {
        "instance_id": task.instance_id,
        "repo": task.repo,
        "base_commit": task.base_commit,
        "graph_ready": False,
        "graph_signature_sha256": None,
        "node_count": None,
        "candidate_count": candidate_count,
        "edge_counts": {relation: 0 for relation in STRUCTURAL_RELATIONS},
        "parse_failure_count": 0,
        "invalid_edge_count": 0,
        "self_loop_count": 0,
        "reverse_call_exact_inverse": False,
        "deterministic_repeat_checked": False,
        "deterministic_repeat_match": None,
        "error": error,
    }


def _failed_dense_row(task: ReadinessTask, reason: str) -> dict:
    return {
        "instance_id": task.instance_id,
        "repo": task.repo,
        "candidate_count": None,
        "candidate_fingerprint": None,
        "cache_available": False,
        "cache_valid": False,
        "fingerprint_mismatch": False,
        "invalid_reason": reason,
        "miss_classification": "A_ORDINARY_MISSING_CACHE",
    }


def _failed_classification(task: ReadinessTask, reason: str) -> dict:
    return {
        "instance_id": task.instance_id,
        "repo": task.repo,
        "classification": "A_ORDINARY_MISSING_CACHE",
        "source_cache_path": None,
        "source_candidate_fingerprint": None,
        "current_candidate_fingerprint": None,
        "changed_candidate_identities": {"source_only": [], "current_only": []},
        "audited_symlink_fallback_shape": False,
        "invalid_reason": reason,
        "rows_reusable_from_compatible_cache": 0,
        "rows_requiring_new_encoding": 0,
    }


if __name__ == "__main__":
    raise SystemExit(main())
