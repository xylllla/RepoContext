from __future__ import annotations

import argparse
import gc
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.schema import load_dataset_instances_jsonl  # noqa: E402
from repo_context.dense import (  # noqa: E402
    DENSE_MODEL_ID,
    DENSE_NORMALIZE_EMBEDDINGS,
    DENSE_QUERY_PREFIX,
    DenseEmbeddingCache,
    SentenceTransformerEmbeddingBackend,
    dense_method_config,
)
from repo_context.evaluation.evaluator import (  # noqa: E402
    _method_config,
    prepare_evaluation_case,
)
from repo_context.evaluation.metrics import candidate_fingerprint  # noqa: E402
from repo_context.evaluation.phase7c2 import FrozenStageOneRetriever, stage_one_fingerprint  # noqa: E402
from repo_context.evaluation.phase7c3 import SELECTED_PARAMETERS  # noqa: E402
from repo_context.evaluation.phase8a import (  # noqa: E402
    EXPECTED_DENSE_MAX_SEQ_LENGTH,
    EXPECTED_DENSE_REVISION,
    EXPECTED_EMBEDDING_DIMENSION,
    audit_dense_cache_entry,
    dense_cache_metadata,
    load_cache_catalog,
)
from repo_context.evaluation.phase8a_gpu import (  # noqa: E402
    FINAL_METHOD_FINGERPRINT,
    load_readiness_contract,
    verify_evaluation_descendant,
    verify_inventory_row,
)
from repo_context.evaluation.phase8b import (  # noqa: E402
    CAMPAIGN,
    EXPECTED_TEST_TASK_COUNT,
    FINAL_METHOD_ID,
    OFFICIAL_METHODS,
    PHASE,
    PHASE8A_GPU_READY_COMMIT,
    PHASE8A_GPU_READY_TAG,
    RANDOM_SEED,
    TOP_K,
    aggregate_method_results,
    audit_candidate_fairness,
    build_difficulty_slices,
    build_evaluation_manifest,
    build_final_payload,
    build_method_summary,
    build_rank_changes,
    build_repository_slices,
    build_task_result,
    compare_reproduction,
    derive_complete_symbol_denominator,
    evaluate_method_ranking,
    frozen_v1_configuration,
    git_output,
    publish_artifacts_atomically,
    render_summary,
    select_reproducibility_subset,
    sha256_file,
    validate_complete_campaign,
    validate_current_dense_cache,
    validate_frozen_v1_configuration,
    validate_graph_gate,
    validate_official_methods,
    validate_task_result,
    verify_phase8a_gpu_gate,
)
from repo_context.hybrid import (  # noqa: E402
    RRF_K,
    RRF_SOURCE_DEPTH,
    hybrid_method_config,
    reciprocal_rank_fusion,
)
from repo_context.repocontext_v1 import RepoContextV1Retriever  # noqa: E402
from repo_context.retrievers import (  # noqa: E402
    BM25Retriever,
    PathRetriever,
    RandomRetriever,
    RetrievalResult,
    StructureAwareRetriever,
    candidate_identity,
)
from repo_context.structure_graph import build_structure_graph  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the first and only official locked RepoContext Test90 campaign."
    )
    parser.add_argument("--test", default="data/dataset_v1/final/test.jsonl")
    parser.add_argument("--readiness-dir", default="data/phase8a")
    parser.add_argument("--phase8a-gpu-dir", default="data/phase8a_gpu")
    parser.add_argument("--output-dir", default="data/phase8b")
    parser.add_argument("--work-dir", default="data/.phase8b_work")
    parser.add_argument("--repo-cache-dir", default="data/cache/repos")
    parser.add_argument("--dense-cache-dir", default="data/cache/embeddings")
    parser.add_argument("--git-timeout", type=int, default=1800)
    parser.add_argument("--dense-batch-size", type=int, default=4)
    parser.add_argument("--dense-device", default="cpu")
    parser.add_argument(
        "--confirm-one-shot-test90",
        action="store_true",
        help="Confirm that this invocation is the official locked Test90 campaign.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if not args.confirm_one_shot_test90:
        raise RuntimeError("Refusing Test90 metrics without --confirm-one-shot-test90.")
    validate_official_methods(OFFICIAL_METHODS)
    validate_frozen_v1_configuration(frozen_v1_configuration())
    if Path(args.output_dir).exists():
        raise FileExistsError(
            f"Official Phase 8B output already exists; refusing a second campaign: {args.output_dir}"
        )

    evaluation_commit, freeze = _verify_pre_result_freeze()
    _run_pre_result_validators(args)
    instances = load_dataset_instances_jsonl(args.test)
    if len(instances) != EXPECTED_TEST_TASK_COUNT:
        raise ValueError(f"Phase 8B requires exactly 90 Test tasks, got {len(instances)}")
    instance_ids = [instance.instance_id for instance in instances]
    if len(set(instance_ids)) != EXPECTED_TEST_TASK_COUNT:
        raise ValueError("Phase 8B Test90 contains duplicate instance IDs")

    readiness_contract = load_readiness_contract(args.readiness_dir, args.test)
    readiness = readiness_contract.manifest
    inventory = readiness_contract.inventory
    if list(inventory) != instance_ids:
        raise ValueError("Phase 8A inventory order/membership differs from frozen Test90")

    phase8a_gpu_dir = Path(args.phase8a_gpu_dir)
    phase8a_gpu_manifest = _load_json(phase8a_gpu_dir / "final_manifest.json")
    phase8a_gpu_audit = _load_json(phase8a_gpu_dir / "final_dense_cache_audit.json")
    phase8a_gate = verify_phase8a_gpu_gate(
        phase8a_gpu_manifest,
        phase8a_gpu_audit,
        instance_ids,
    )
    print("pre-result gate: Phase 8A-GPU Dense cache 90/90 PASS", flush=True)

    backend = SentenceTransformerEmbeddingBackend(
        model_id=DENSE_MODEL_ID,
        device=args.dense_device,
    )
    _validate_backend(backend)
    method_configs = _method_configs(backend, args.dense_batch_size)

    contract = _build_work_contract(
        args=args,
        evaluation_commit=evaluation_commit,
        instance_ids=instance_ids,
        method_configs=method_configs,
        readiness=readiness,
        phase8a_gate=phase8a_gate,
    )
    work = Path(args.work_dir)
    tasks_dir = work / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    _verify_or_create_contract(work / "contract.json", contract)

    cache_catalog = load_cache_catalog(args.dense_cache_dir)
    completed: dict[str, dict[str, Any]] = {}
    for number, instance in enumerate(instances, start=1):
        checkpoint = tasks_dir / f"{number:03d}.json"
        if checkpoint.is_file():
            row = _load_json(checkpoint)
            validate_task_result(row)
            if row.get("instance_id") != instance.instance_id:
                raise ValueError(f"Checkpoint membership mismatch at task {number}")
            completed[instance.instance_id] = row
            print(
                f"task {number:02d}/90 {instance.instance_id} {instance.repo} status=resumed",
                flush=True,
            )
            continue
        row = _evaluate_instance(
            instance,
            inventory=inventory[instance.instance_id],
            backend=backend,
            cache_catalog=cache_catalog,
            repo_cache_dir=args.repo_cache_dir,
            dense_cache_dir=args.dense_cache_dir,
            git_timeout=args.git_timeout,
        )
        _write_json_atomic(checkpoint, row)
        completed[instance.instance_id] = row
        print(
            f"task {number:02d}/90 {instance.instance_id} {instance.repo} status=complete",
            flush=True,
        )
        gc.collect()

    rows = [completed[instance_id] for instance_id in instance_ids]
    validate_complete_campaign(rows, instance_ids)
    candidate_fairness = audit_candidate_fairness(rows)
    complete_symbol_denominator = derive_complete_symbol_denominator(instances)

    subset_ids = select_reproducibility_subset(rows)
    instances_by_id = {instance.instance_id: instance for instance in instances}
    repeated_rows = []
    for number, instance_id in enumerate(subset_ids, start=1):
        instance = instances_by_id[instance_id]
        repeated_rows.append(
            _evaluate_instance(
                instance,
                inventory=inventory[instance_id],
                backend=backend,
                cache_catalog=cache_catalog,
                repo_cache_dir=args.repo_cache_dir,
                dense_cache_dir=args.dense_cache_dir,
                git_timeout=args.git_timeout,
            )
        )
        print(
            f"repro {number}/3 {instance.instance_id} {instance.repo} status=complete",
            flush=True,
        )
        gc.collect()
    reproducibility = compare_reproduction(rows, repeated_rows)
    if reproducibility["status"] != "PASS":
        raise RuntimeError(f"BLOCKED_REPRODUCIBILITY: {reproducibility}")

    method_results = aggregate_method_results(rows, method_configs)
    method_summary = build_method_summary(method_results)
    if method_summary["file_denominator"] != EXPECTED_TEST_TASK_COUNT:
        raise ValueError("Official File denominator is not 90")
    if method_summary["complete_symbol_denominator"] != complete_symbol_denominator:
        raise ValueError("Complete-symbol denominator was not derived from frozen Test Gold status")
    rank_changes = build_rank_changes(rows)
    repository_slices = build_repository_slices(rows)
    difficulty_slices = build_difficulty_slices(rows)
    graph_gate_summary = _summarize_graph_gates(rows)

    dataset_identity = _dataset_identity(args.test)
    phase7c4_identity = {
        "final_method_tag": "repocontext-v1-final",
        "final_method_commit": freeze.final_method_commit,
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "final_manifest_sha256": sha256_file(
            "data/phase7c4/repocontext_v1_final_manifest.json"
        ),
        "phase8_protocol_lock_sha256": sha256_file(
            "data/phase7c4/phase8_protocol_lock.json"
        ),
    }
    phase8a_gpu_identity = {
        "tag": PHASE8A_GPU_READY_TAG,
        "commit": PHASE8A_GPU_READY_COMMIT,
        "final_manifest_sha256": sha256_file(phase8a_gpu_dir / "final_manifest.json"),
        "final_dense_cache_audit_sha256": sha256_file(
            phase8a_gpu_dir / "final_dense_cache_audit.json"
        ),
        "status": phase8a_gpu_manifest["status"],
    }
    evaluation_manifest = build_evaluation_manifest(
        evaluation_commit=evaluation_commit,
        complete_symbol_denominator=complete_symbol_denominator,
        candidate_fairness=candidate_fairness,
        graph_gate_summary=graph_gate_summary,
        reproducibility=reproducibility,
        dataset_identity=dataset_identity,
        phase7c4_identity=phase7c4_identity,
        phase8a_gpu_identity=phase8a_gpu_identity,
    )
    final_payload = build_final_payload(
        method_results,
        method_summary,
        candidate_fairness,
        reproducibility,
    )
    summary = render_summary(method_summary, rank_changes, reproducibility)
    publish_artifacts_atomically(
        args.output_dir,
        final_payload=final_payload,
        method_results=method_results,
        method_summary=method_summary,
        per_task_results=rows,
        rank_changes=rank_changes,
        repository_slices=repository_slices,
        difficulty_slices=difficulty_slices,
        evaluation_manifest=evaluation_manifest,
        summary_markdown=summary,
    )
    print(f"Phase 8B atomic publication: COMPLETE at {args.output_dir}", flush=True)
    return 0


def _verify_pre_result_freeze() -> tuple[str, Any]:
    source_status = git_output(
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--",
        "repo_context",
        "scripts",
        "tests",
    )
    if source_status:
        raise RuntimeError(
            "Phase 8B runner/source/tests must be committed before Test metrics: "
            f"{source_status.splitlines()[:10]}"
        )
    evaluation_commit = git_output("rev-parse", "HEAD")
    phase8a_commit = git_output("rev-parse", f"{PHASE8A_GPU_READY_TAG}^{{commit}}")
    if phase8a_commit != PHASE8A_GPU_READY_COMMIT:
        raise RuntimeError(
            f"Phase 8A-GPU tag moved: {phase8a_commit} != {PHASE8A_GPU_READY_COMMIT}"
        )
    ancestor = subprocess.run(
        ["git", "merge-base", "--is-ancestor", phase8a_commit, evaluation_commit],
        check=False,
        capture_output=True,
    )
    if ancestor.returncode != 0:
        raise RuntimeError("Phase 8B evaluation commit is not a descendant of phase8a-gpu-ready")
    freeze = verify_evaluation_descendant()
    if freeze.method_fingerprint != FINAL_METHOD_FINGERPRINT:
        raise RuntimeError("Final method fingerprint mismatch")
    print(
        f"pre-result gate: freeze PASS commit={evaluation_commit} "
        f"fingerprint={FINAL_METHOD_FINGERPRINT}",
        flush=True,
    )
    return evaluation_commit, freeze


def _run_pre_result_validators(args: argparse.Namespace) -> None:
    commands = (
        ("pytest", [sys.executable, "-m", "pytest", "-q"]),
        (
            "dataset",
            [
                sys.executable,
                "scripts/validate_dataset_v1.py",
                "--final-dir",
                "data/dataset_v1/final",
                "--dataset-root",
                "data/dataset_v1",
                "--cache-dir",
                args.repo_cache_dir,
            ],
        ),
        ("baselines", [sys.executable, "scripts/validate_baselines_v1.py"]),
    )
    for label, command in commands:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
        if result.returncode != 0:
            raise RuntimeError(
                f"Pre-result {label} validator failed:\n{result.stdout}\n{result.stderr}"
            )
        print(f"pre-result gate: {label} PASS", flush=True)


def _validate_backend(backend: Any) -> None:
    checks = {
        "model_id": (DENSE_MODEL_ID, backend.model_id),
        "model_revision": (EXPECTED_DENSE_REVISION, backend.model_revision),
        "max_seq_length": (EXPECTED_DENSE_MAX_SEQ_LENGTH, backend.max_seq_length),
        "embedding_dimension": (EXPECTED_EMBEDDING_DIMENSION, backend.embedding_dimension),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    if mismatches:
        raise RuntimeError(f"Frozen Dense backend mismatch: {mismatches}")


def _method_configs(backend: Any, batch_size: int) -> dict[str, dict[str, Any]]:
    bm25_config = _method_config("bm25", RANDOM_SEED)
    dense_config = dense_method_config(
        backend,
        batch_size=batch_size,
        normalize_embeddings=DENSE_NORMALIZE_EMBEDDINGS,
    )
    configs = {
        "random": _method_config("random", RANDOM_SEED),
        "path": _method_config("path", RANDOM_SEED),
        "bm25": bm25_config,
        "dense_coderank": dense_config,
        "hybrid_rrf": hybrid_method_config(
            dense_config=dense_config,
            bm25_config=bm25_config,
            rrf_k=RRF_K,
            source_depth=RRF_SOURCE_DEPTH,
        ),
        "structure": _method_config("structure", RANDOM_SEED),
        FINAL_METHOD_ID: frozen_v1_configuration(),
    }
    validate_official_methods(configs.keys())
    validate_frozen_v1_configuration(configs[FINAL_METHOD_ID])
    return configs


def _evaluate_instance(
    instance: Any,
    *,
    inventory: Mapping[str, Any],
    backend: Any,
    cache_catalog: Sequence[tuple[Path, dict[str, Any]]],
    repo_cache_dir: str | Path,
    dense_cache_dir: str | Path,
    git_timeout: int,
) -> dict[str, Any]:
    started = time.perf_counter()
    case = prepare_evaluation_case(
        instance,
        cache_dir=repo_cache_dir,
        git_timeout=git_timeout,
    )
    current_fingerprint = candidate_fingerprint(case.index.chunks)
    if current_fingerprint != case.candidate_fingerprint:
        raise RuntimeError(f"Candidate fingerprint recomputation failed for {instance.instance_id}")
    task_proxy = type(
        "ReadinessTaskProxy",
        (),
        {
            "instance_id": instance.instance_id,
            "repo": instance.repo,
            "base_commit": instance.base_commit,
        },
    )()
    verify_inventory_row(task_proxy, case.index, case.candidate_fingerprint, inventory)
    dense_audit, _classification = audit_dense_cache_entry(
        task_proxy,
        case.index,
        case.candidate_fingerprint,
        cache_dir=dense_cache_dir,
        cache_catalog=cache_catalog,
    )
    validate_current_dense_cache(dense_audit)

    graph = build_structure_graph(case.index)
    graph_gate = validate_graph_gate(graph, len(case.candidates))
    query = instance.query
    random_results = RandomRetriever(case.index, seed=RANDOM_SEED).retrieve(query, top_k=TOP_K)
    path_results = PathRetriever(case.index).retrieve(query, top_k=TOP_K)
    bm25 = BM25Retriever(case.index)
    bm25_results = bm25.retrieve(query, top_k=RRF_SOURCE_DEPTH)
    dense_results, dense_diagnostics = _dense_cache_only_ranking(
        case,
        backend=backend,
        dense_cache_dir=dense_cache_dir,
        top_k=RRF_SOURCE_DEPTH,
    )
    stage_one = reciprocal_rank_fusion(
        {"bm25": bm25_results, "dense": dense_results},
        rrf_k=RRF_K,
        source_depth=RRF_SOURCE_DEPTH,
    )
    stage_one_sha = stage_one_fingerprint(stage_one)
    structure_results = StructureAwareRetriever(case.index).retrieve(query, top_k=TOP_K)
    v1 = RepoContextV1Retriever(
        case.index,
        parameters=SELECTED_PARAMETERS,
        variant="V1",
        graph=graph,
        stage_one=FrozenStageOneRetriever(stage_one),
    )
    v1_results = v1.rerank_stage_one(stage_one, top_k=TOP_K)

    rankings = {
        "random": random_results,
        "path": path_results,
        "bm25": bm25_results[:TOP_K],
        "dense_coderank": dense_results[:TOP_K],
        "hybrid_rrf": stage_one[:TOP_K],
        "structure": structure_results,
        FINAL_METHOD_ID: v1_results,
    }
    validate_official_methods(rankings.keys())
    graph_signature = str(graph_gate["graph_signature_sha256"])
    method_records = {}
    for method, ranking in rankings.items():
        diagnostics: dict[str, Any] = {}
        if method == "dense_coderank":
            diagnostics = dense_diagnostics
        elif method == "hybrid_rrf":
            diagnostics = {
                "rrf_k": RRF_K,
                "source_depth": RRF_SOURCE_DEPTH,
                "bm25_source_count": len(bm25_results),
                "dense_source_count": len(dense_results),
                "dense_cache_hit": True,
            }
        elif method == FINAL_METHOD_ID:
            diagnostics = dict(v1.last_diagnostics)
        method_records[method] = evaluate_method_ranking(
            case,
            method,
            ranking,
            graph_signature=graph_signature,
            stage_one_fingerprint_sha256=stage_one_sha,
            diagnostics=diagnostics,
        )

    dense_gate = {
        "status": "PASS",
        "cache_valid": True,
        "candidate_fingerprint_match": True,
        "miss_classification": dense_audit["miss_classification"],
        "cache_path": dense_audit["cache_path"],
        "candidate_documents_encoded": False,
        "query_embedding_computed": True,
    }
    row = build_task_result(
        instance,
        method_records,
        dense_cache_gate=dense_gate,
        graph_gate=graph_gate,
        runtime_seconds=time.perf_counter() - started,
    )
    del graph, case
    return row


def _dense_cache_only_ranking(
    case: Any,
    *,
    backend: Any,
    dense_cache_dir: str | Path,
    top_k: int,
) -> tuple[list[RetrievalResult], dict[str, Any]]:
    metadata = dense_cache_metadata(case.index, case.candidate_fingerprint)
    cache = DenseEmbeddingCache(dense_cache_dir)
    embeddings = cache.load(metadata)
    if embeddings is None:
        raise RuntimeError(
            f"Dense cache became unavailable before ranking {case.instance.instance_id}"
        )
    query_started = time.perf_counter()
    query_values = np.asarray(
        backend.encode_query([DENSE_QUERY_PREFIX + case.instance.query], batch_size=1),
        dtype=np.float32,
    )
    if query_values.shape != (1, EXPECTED_EMBEDDING_DIMENSION):
        raise ValueError(f"Dense query embedding shape mismatch: {query_values.shape}")
    norms = np.linalg.norm(query_values, axis=1, keepdims=True)
    query_values = query_values / np.maximum(norms, 1e-12)
    query_seconds = time.perf_counter() - query_started
    ordered_chunks = sorted(case.index.chunks, key=candidate_identity)
    scores = embeddings @ query_values[0]
    results = [
        RetrievalResult(
            chunk=chunk,
            score=float(scores[index]),
            explanation={"method": "dense_coderank", "similarity": "cosine"},
        )
        for index, chunk in enumerate(ordered_chunks)
    ]
    results.sort(key=lambda result: (-result.score, candidate_identity(result.chunk)))
    diagnostics = {
        "candidate_count": len(ordered_chunks),
        "device": str(backend.device),
        "cache_hit": True,
        "candidate_encoding_seconds": 0.0,
        "candidate_documents_encoded": False,
        "query_encoding_seconds": query_seconds,
        "max_seq_length": backend.max_seq_length,
        "embedding_dimension": EXPECTED_EMBEDDING_DIMENSION,
        "normalized_embeddings": True,
    }
    del embeddings, scores, query_values
    return results[:top_k], diagnostics


def _build_work_contract(
    *,
    args: argparse.Namespace,
    evaluation_commit: str,
    instance_ids: Sequence[str],
    method_configs: Mapping[str, Mapping[str, Any]],
    readiness: Mapping[str, Any],
    phase8a_gate: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "phase": PHASE,
        "campaign": CAMPAIGN,
        "status": "in_progress_private_working_state",
        "evaluation_commit": evaluation_commit,
        "test_path": Path(args.test).as_posix(),
        "test_sha256": sha256_file(args.test),
        "instance_ids": list(instance_ids),
        "methods": list(OFFICIAL_METHODS),
        "method_configs": dict(method_configs),
        "top_k": TOP_K,
        "random_seed": RANDOM_SEED,
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "readiness_manifest_sha256": sha256_file(
            Path(args.readiness_dir) / "readiness_manifest.json"
        ),
        "phase8a_gpu_gate": dict(phase8a_gate),
        "phase8a_gpu_manifest_sha256": sha256_file(
            Path(args.phase8a_gpu_dir) / "final_manifest.json"
        ),
        "readiness_task_count": readiness.get("test_task_count"),
        "candidate_documents_may_be_encoded": False,
        "partial_metrics_may_be_printed": False,
    }


def _verify_or_create_contract(path: Path, expected: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        observed = _load_json(path)
        if observed != expected:
            raise RuntimeError("Existing Phase 8B working state uses another frozen contract")
        return
    _write_json_atomic(path, expected)


def _summarize_graph_gates(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    failures = [
        str(row["instance_id"])
        for row in rows
        if row.get("graph_gate", {}).get("status") != "PASS"
    ]
    if failures:
        raise ValueError(f"Graph gate failures: {failures}")
    return {
        "status": "PASS",
        "task_count": len(rows),
        "node_count_matches_candidate_count": len(rows),
        "invalid_edge_count": 0,
        "self_loop_count": 0,
        "reverse_call_exact_inverse_count": len(rows),
    }


def _dataset_identity(test_path: str | Path) -> dict[str, Any]:
    integrity_path = Path("data/dataset_v1/final/integrity.json")
    integrity = _load_json(integrity_path)
    expected_test_sha = integrity["files"]["test.jsonl"]["sha256"]
    observed_test_sha = sha256_file(test_path)
    if observed_test_sha != expected_test_sha:
        raise RuntimeError(
            f"Frozen Test90 SHA mismatch: {observed_test_sha} != {expected_test_sha}"
        )
    return {
        "integrity_path": integrity_path.as_posix(),
        "integrity_sha256": sha256_file(integrity_path),
        "test_path": Path(test_path).as_posix(),
        "test_sha256": observed_test_sha,
        "frozen_file_sha256": {
            name: item["sha256"] for name, item in integrity["files"].items()
        },
    }


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temporary, path)


def _load_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    with Path(path).open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


if __name__ == "__main__":
    raise SystemExit(main())
