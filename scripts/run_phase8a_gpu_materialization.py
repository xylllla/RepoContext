from __future__ import annotations

import argparse
import gc
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.repository import prepare_repository  # noqa: E402
from repo_context.dense import SentenceTransformerEmbeddingBackend  # noqa: E402
from repo_context.evaluation.metrics import candidate_fingerprint  # noqa: E402
from repo_context.evaluation.phase8a import (  # noqa: E402
    audit_dense_cache_entry,
    load_cache_catalog,
)
from repo_context.evaluation.phase8a_gpu import (  # noqa: E402
    EXPECTED_TEST_TASK_COUNT,
    PHASE,
    ReadinessContract,
    ReadinessTask,
    assert_metric_firewall,
    build_final_manifest,
    build_progress_manifest,
    build_storage_summary,
    gpu_environment,
    load_existing_progress,
    load_existing_records,
    load_readiness_contract,
    materialize_candidate_cache,
    render_summary,
    reproducibility_spot_check,
    reused_cache_record,
    scan_artifact_metric_firewall,
    select_spot_check_ids,
    summarize_final_audit,
    validate_backend,
    verify_evaluation_descendant,
    verify_inventory_row,
    write_json_atomic,
    write_jsonl_atomic,
    write_text_atomic,
)
from repo_context.index import RepoIndex  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Materialize frozen Test90 Dense candidate caches without queries, "
            "ranking, Gold access, or metrics."
        )
    )
    parser.add_argument("--test", default="data/dataset_v1/final/test.jsonl")
    parser.add_argument("--readiness-dir", default="data/phase8a")
    parser.add_argument("--output-dir", default="data/phase8a_gpu")
    parser.add_argument("--repo-cache-dir", default="data/cache/repos")
    parser.add_argument("--dense-cache-dir", default="data/cache/embeddings")
    parser.add_argument("--git-timeout", type=int, default=1800)
    parser.add_argument("--batch-size", type=int, choices=(1, 2, 4), default=4)
    parser.add_argument("--device", default="cuda")
    parser.add_argument(
        "--persistent-storage-confirmed",
        action="store_true",
        help="Confirm that repository and Dense caches survive GPU shutdown.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if not args.persistent_storage_confirmed:
        raise RuntimeError(
            "Refusing GPU materialization until persistent cache storage is confirmed."
        )
    if not str(args.device).lower().startswith("cuda"):
        raise RuntimeError("Phase 8A-GPU forbids substantial CPU encoding.")

    environment = gpu_environment()
    print(
        f"GPU environment: {environment['gpu_model']} "
        f"CUDA={environment['cuda_runtime']} torch={environment['pytorch_version']}",
        flush=True,
    )
    freeze = verify_evaluation_descendant()
    print(
        f"Frozen method: PASS fingerprint={freeze.method_fingerprint}",
        flush=True,
    )
    contract = load_readiness_contract(args.readiness_dir, args.test)
    print(
        f"Phase 8A readiness: tasks={len(contract.tasks)} "
        f"ready={contract.manifest['checkout_ready_count']}/90",
        flush=True,
    )

    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    progress_path = output / "materialization_progress.json"
    records_path = output / "materialization_records.jsonl"

    pre_records, pre_classes = _run_cache_audit(
        contract,
        repo_cache_dir=args.repo_cache_dir,
        dense_cache_dir=args.dense_cache_dir,
        git_timeout=args.git_timeout,
        label="pre-audit",
    )
    pre_by_id = {record["instance_id"]: record for record in pre_records}
    class_by_id = {record["instance_id"]: record for record in pre_classes}
    pre_counts = Counter(record["miss_classification"] for record in pre_records)
    valid_before = pre_counts.get("VALID_EXACT_CACHE", 0)
    ordinary_missing = pre_counts.get("A_ORDINARY_MISSING_CACHE", 0)
    blocked_classes = {
        key: value
        for key, value in pre_counts.items()
        if key not in {"VALID_EXACT_CACHE", "A_ORDINARY_MISSING_CACHE"} and value
    }
    print(
        f"Pre-audit: valid={valid_before} ordinary_missing={ordinary_missing} "
        f"blocked={blocked_classes}",
        flush=True,
    )
    if blocked_classes:
        raise RuntimeError(f"Pre-materialization cache audit is BLOCKED: {blocked_classes}")

    existing_progress = load_existing_progress(progress_path)
    records = load_existing_records(records_path)
    _validate_existing_records(records, contract.inventory)
    failed_ids = set(
        existing_progress.get("failed_instance_ids", []) if existing_progress else []
    )
    prior_active = existing_progress.get("active_instance_id") if existing_progress else None
    initial_valid = (
        int(existing_progress["initial_valid"])
        if existing_progress is not None
        else valid_before
    )

    for task in contract.tasks:
        pre = pre_by_id[task.instance_id]
        if not pre["cache_valid"]:
            if task.instance_id in records and records[task.instance_id].get(
                "cache_valid_after"
            ):
                raise RuntimeError(
                    f"Previously completed cache is no longer valid: {task.instance_id}"
                )
            continue
        failed_ids.discard(task.instance_id)
        if task.instance_id not in records:
            records[task.instance_id] = reused_cache_record(
                task,
                contract.inventory[task.instance_id],
                pre,
                recovered_after_interruption=(prior_active == task.instance_id),
            )

    _persist_incremental_state(
        progress_path,
        records_path,
        contract,
        records,
        initial_valid=initial_valid,
        failed_ids=failed_ids,
        active_instance_id=None,
    )

    missing_tasks = [
        task for task in contract.tasks if not pre_by_id[task.instance_id]["cache_valid"]
    ]
    backend = None
    if missing_tasks:
        backend = SentenceTransformerEmbeddingBackend(device=args.device)
        validate_backend(backend)
        print(
            f"Dense backend: model={backend.model_id} revision={backend.model_revision} "
            f"dim={backend.embedding_dimension} max_len={backend.max_seq_length} "
            f"device={backend.device}",
            flush=True,
        )

    batch_sizes = tuple(size for size in (args.batch_size, 2, 1) if size <= args.batch_size)
    for number, task in enumerate(missing_tasks, start=1):
        failed_ids.discard(task.instance_id)
        _persist_incremental_state(
            progress_path,
            records_path,
            contract,
            records,
            initial_valid=initial_valid,
            failed_ids=failed_ids,
            active_instance_id=task.instance_id,
        )
        try:
            index, fingerprint = _prepare_index(
                task,
                contract.inventory[task.instance_id],
                repo_cache_dir=args.repo_cache_dir,
                git_timeout=args.git_timeout,
            )
            assert backend is not None
            record = materialize_candidate_cache(
                task,
                index,
                fingerprint,
                backend=backend,
                cache_dir=args.dense_cache_dir,
                batch_sizes=batch_sizes,
            )
            post, _ = audit_dense_cache_entry(
                task,
                index,
                fingerprint,
                cache_dir=args.dense_cache_dir,
                cache_catalog=load_cache_catalog(args.dense_cache_dir),
            )
            if not post["cache_valid"]:
                raise RuntimeError(
                    f"Immediate post-save validation failed for {task.instance_id}: {post}"
                )
            records[task.instance_id] = record
            _persist_incremental_state(
                progress_path,
                records_path,
                contract,
                records,
                initial_valid=initial_valid,
                failed_ids=failed_ids,
                active_instance_id=None,
            )
            print(
                f"encoded {number:02d}/{len(missing_tasks)} {task.instance_id} "
                f"rows={record['encoded_row_count']} seconds={record['encoding_seconds']:.2f} "
                f"batch={record['batch_size']} valid=true",
                flush=True,
            )
            del index
            gc.collect()
        except Exception:
            failed_ids.add(task.instance_id)
            _persist_incremental_state(
                progress_path,
                records_path,
                contract,
                records,
                initial_valid=initial_valid,
                failed_ids=failed_ids,
                active_instance_id=task.instance_id,
            )
            raise

    final_records, _ = _run_cache_audit(
        contract,
        repo_cache_dir=args.repo_cache_dir,
        dense_cache_dir=args.dense_cache_dir,
        git_timeout=args.git_timeout,
        label="final-audit",
    )
    final_audit = summarize_final_audit(final_records)
    final_ready = (
        final_audit["task_count"] == EXPECTED_TEST_TASK_COUNT
        and final_audit["available_cache_count"] == EXPECTED_TEST_TASK_COUNT
        and final_audit["valid_cache_count"] == EXPECTED_TEST_TASK_COUNT
        and final_audit["missing_cache_count"] == 0
        and final_audit["invalid_cache_count"] == 0
        and final_audit["candidate_fingerprint_mismatch_count"] == 0
    )
    status = "READY_FOR_PHASE_8B" if final_ready else "BLOCKED"

    ordered_records = _ordered_records(contract, records)
    storage = build_storage_summary(ordered_records)
    storage["persistent_storage_confirmed"] = True
    storage["dense_cache_root"] = Path(args.dense_cache_dir).resolve().as_posix()
    spot_ids = select_spot_check_ids(contract.inventory)
    spot_results = []
    tasks_by_id = {task.instance_id: task for task in contract.tasks}
    for size_class, instance_id in spot_ids.items():
        task = tasks_by_id[instance_id]
        index, fingerprint = _prepare_index(
            task,
            contract.inventory[instance_id],
            repo_cache_dir=args.repo_cache_dir,
            git_timeout=args.git_timeout,
        )
        spot_results.append(
            reproducibility_spot_check(
                task,
                index,
                fingerprint,
                cache_dir=args.dense_cache_dir,
                size_class=size_class,
            )
        )
        del index
        gc.collect()
    spot_payload = {"phase": PHASE, "status": "PASS", "records": spot_results}
    manifest = build_final_manifest(
        freeze=freeze,
        environment=environment,
        initial_valid_count=initial_valid,
        final_audit=final_audit,
        records=ordered_records,
        storage=storage,
        status=status,
    )

    write_jsonl_atomic(records_path, ordered_records)
    write_json_atomic(output / "final_dense_cache_audit.json", final_audit)
    write_json_atomic(output / "cache_storage_summary.json", storage)
    write_json_atomic(output / "reproducibility_spot_check.json", spot_payload)
    write_json_atomic(output / "final_manifest.json", manifest)
    write_text_atomic(output / "summary.md", render_summary(manifest, storage))
    scan_artifact_metric_firewall(output)

    print(f"status={status}")
    print(f"initial_dense_valid={initial_valid}/90")
    print(f"final_dense_valid={final_audit['valid_cache_count']}/90")
    print(f"encoded_tasks={manifest['encoded_task_count']}")
    print(f"encoded_rows={manifest['encoded_row_count']}")
    print("test90_metrics_computed=false")
    print("test90_gold_ranks_computed=false")
    print("retrieval_ranking_executed=false")
    return 0 if final_ready else 1


def _run_cache_audit(
    contract: ReadinessContract,
    *,
    repo_cache_dir: str | Path,
    dense_cache_dir: str | Path,
    git_timeout: int,
    label: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    classifications: list[dict[str, Any]] = []
    catalog = load_cache_catalog(dense_cache_dir)
    for number, task in enumerate(contract.tasks, start=1):
        index, fingerprint = _prepare_index(
            task,
            contract.inventory[task.instance_id],
            repo_cache_dir=repo_cache_dir,
            git_timeout=git_timeout,
        )
        record, classification = audit_dense_cache_entry(
            task,
            index,
            fingerprint,
            cache_dir=dense_cache_dir,
            cache_catalog=catalog,
        )
        record["cache_candidate_fingerprint"] = fingerprint
        record["candidate_fingerprint_match"] = True
        assert_metric_firewall(record)
        records.append(record)
        classifications.append(classification)
        print(
            f"{label} {number:02d}/90 {task.instance_id} "
            f"candidates={len(index.chunks)} cache={record['miss_classification']}",
            flush=True,
        )
        del index
        gc.collect()
    return records, classifications


def _prepare_index(
    task: ReadinessTask,
    expected: Mapping[str, Any],
    *,
    repo_cache_dir: str | Path,
    git_timeout: int,
) -> tuple[RepoIndex, str]:
    prepared = prepare_repository(
        task.repo,
        task.base_commit,
        cache_dir=repo_cache_dir,
        timeout=git_timeout,
    )
    if not prepared.ok or prepared.path is None:
        raise RuntimeError(
            f"Repository preparation failed for {task.instance_id}: "
            f"{prepared.status}: {prepared.reason}"
        )
    index = RepoIndex.build(prepared.path)
    fingerprint = candidate_fingerprint(index.chunks)
    verify_inventory_row(task, index, fingerprint, expected)
    return index, fingerprint


def _persist_incremental_state(
    progress_path: Path,
    records_path: Path,
    contract: ReadinessContract,
    records: Mapping[str, Mapping[str, Any]],
    *,
    initial_valid: int,
    failed_ids: set[str],
    active_instance_id: str | None,
) -> None:
    ordered = _ordered_records(contract, records, require_all=False)
    write_jsonl_atomic(records_path, ordered)
    progress = build_progress_manifest(
        initial_valid=initial_valid,
        inventory=contract.inventory,
        records=records,
        failed_instance_ids=failed_ids,
        active_instance_id=active_instance_id,
    )
    write_json_atomic(progress_path, progress)


def _ordered_records(
    contract: ReadinessContract,
    records: Mapping[str, Mapping[str, Any]],
    *,
    require_all: bool = True,
) -> list[dict[str, Any]]:
    if require_all and set(records) != {task.instance_id for task in contract.tasks}:
        missing = [task.instance_id for task in contract.tasks if task.instance_id not in records]
        raise ValueError(f"Materialization records incomplete: {missing}")
    return [dict(records[task.instance_id]) for task in contract.tasks if task.instance_id in records]


def _validate_existing_records(
    records: Mapping[str, Mapping[str, Any]],
    inventory: Mapping[str, Mapping[str, Any]],
) -> None:
    unknown = sorted(set(records) - set(inventory))
    mismatched = sorted(
        instance_id
        for instance_id, record in records.items()
        if (
            record.get("candidate_count") != inventory[instance_id].get("candidate_count")
            or record.get("candidate_fingerprint")
            != inventory[instance_id].get("candidate_fingerprint")
        )
    )
    if unknown or mismatched:
        raise ValueError(
            f"Existing progress differs from readiness inventory: "
            f"unknown={unknown}, mismatched={mismatched}"
        )


if __name__ == "__main__":
    raise SystemExit(main())
