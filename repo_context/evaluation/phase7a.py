from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from repo_context.dataset.schema import DatasetInstance, GoldSymbol, load_dataset_instances_jsonl, normalize_repo_path
from repo_context.dense import (
    DENSE_DOCUMENT_REPRESENTATION,
    DENSE_DOCUMENT_REPRESENTATION_VERSION,
    DENSE_MODEL_ID,
    DENSE_NORMALIZE_EMBEDDINGS,
    DenseEmbeddingCache,
    SentenceTransformerEmbeddingBackend,
    _document_fingerprint,
    _identity_as_list,
)
from repo_context.evaluation.evaluator import EvaluationCase, _aggregate, _method_config, _random_note, evaluate_method
from repo_context.evaluation.metrics import candidate_fingerprint
from repo_context.evaluation.report import write_evaluation_artifacts
from repo_context.retrievers import StructureAwareRetriever, candidate_identity

PHASE7A_METHODS = ("random", "path", "bm25", "dense_coderank", "hybrid_rrf", "structure")
REPOCONTEXT_METHOD = "structure"
BM25_METHOD = "bm25"
DENSE_METHOD = "dense_coderank"
HYBRID_METHOD = "hybrid_rrf"


@dataclass(frozen=True)
class DenseCacheAudit:
    dense_cache_available_tasks: int
    dense_cache_valid_tasks: int
    cache_miss_instance_ids: list[str]
    fingerprint_mismatch_instance_ids: list[str]
    records: list[dict[str, Any]]

    @property
    def ok(self) -> bool:
        return self.dense_cache_valid_tasks == len(self.records)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dense_cache_available_tasks": self.dense_cache_available_tasks,
            "dense_cache_valid_tasks": self.dense_cache_valid_tasks,
            "cache_miss_instance_ids": list(self.cache_miss_instance_ids),
            "fingerprint_mismatch_instance_ids": list(self.fingerprint_mismatch_instance_ids),
            "records": list(self.records),
        }


def load_dev30_dataset(dataset_path: str | Path) -> list[DatasetInstance]:
    path = Path(dataset_path)
    if path.name == "test.jsonl":
        raise ValueError("Phase 7A diagnostic runner refuses Test90 input.")
    instances = load_dataset_instances_jsonl(path)
    if len(instances) != 30:
        raise ValueError(f"Phase 7A expects exactly Dev30, got {len(instances)} rows from {path}.")
    return instances


def audit_dense_cache(
    cases: list[EvaluationCase],
    backend: Any,
    dense_cache_dir: str | Path,
) -> DenseCacheAudit:
    cache = DenseEmbeddingCache(dense_cache_dir)
    records: list[dict[str, Any]] = []
    available = 0
    valid = 0
    misses: list[str] = []
    mismatches: list[str] = []

    for case in cases:
        ordered_chunks = sorted(case.index.chunks, key=candidate_identity)
        documents = [chunk.text for chunk in ordered_chunks]
        metadata = {
            "model_id": backend.model_id,
            "model_revision": backend.model_revision,
            "candidate_fingerprint": case.candidate_fingerprint,
            "candidate_count": len(ordered_chunks),
            "candidate_identities": [_identity_as_list(chunk) for chunk in ordered_chunks],
            "document_fingerprint": _document_fingerprint(documents),
            "document_representation": DENSE_DOCUMENT_REPRESENTATION,
            "document_representation_version": DENSE_DOCUMENT_REPRESENTATION_VERSION,
            "max_seq_length": backend.max_seq_length,
            "normalize_embeddings": DENSE_NORMALIZE_EMBEDDINGS,
        }
        paths = cache.paths_for(metadata)
        cache_available = paths.embeddings_path.exists() and paths.metadata_path.exists()
        cached_metadata: dict[str, Any] | None = None
        if paths.metadata_path.exists():
            try:
                cached_metadata = json.loads(paths.metadata_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                cached_metadata = None
        cache_valid = cache.load(metadata) is not None
        if cache_available:
            available += 1
        if cache_valid:
            valid += 1
        else:
            misses.append(case.instance.instance_id)
        fingerprint_mismatch = (
            cached_metadata is not None
            and cached_metadata.get("candidate_fingerprint") != metadata["candidate_fingerprint"]
        )
        if fingerprint_mismatch:
            mismatches.append(case.instance.instance_id)
        records.append(
            {
                "instance_id": case.instance.instance_id,
                "repo": case.instance.repo,
                "candidate_count": len(ordered_chunks),
                "candidate_fingerprint": case.candidate_fingerprint,
                "model_id": backend.model_id,
                "model_revision": backend.model_revision,
                "document_representation_version": DENSE_DOCUMENT_REPRESENTATION_VERSION,
                "max_seq_length": backend.max_seq_length,
                "normalize_embeddings": DENSE_NORMALIZE_EMBEDDINGS,
                "cache_path": str(paths.path),
                "cache_available": cache_available,
                "cache_valid": cache_valid,
                "fingerprint_mismatch": fingerprint_mismatch,
            }
        )

    return DenseCacheAudit(
        dense_cache_available_tasks=available,
        dense_cache_valid_tasks=valid,
        cache_miss_instance_ids=misses,
        fingerprint_mismatch_instance_ids=mismatches,
        records=records,
    )


def evaluate_prepared_cases(
    cases: list[EvaluationCase],
    methods: tuple[str, ...] = PHASE7A_METHODS,
    *,
    top_k: int = 5,
    seed: int = 42,
    dense_backend: Any | None = None,
    dense_cache_dir: str | Path = "data/cache/embeddings",
    dense_batch_size: int = 32,
    dense_device: str | None = None,
    dense_model_id: str = DENSE_MODEL_ID,
) -> dict[str, dict[str, Any]]:
    method_records: dict[str, list[dict[str, Any]]] = {method: [] for method in methods}
    method_configs: dict[str, dict[str, Any] | None] = {method: None for method in methods}
    for case in cases:
        for method in methods:
            record = evaluate_method(
                case,
                method,
                top_k=top_k,
                seed=seed,
                dense_backend=dense_backend,
                dense_cache_dir=dense_cache_dir,
                dense_batch_size=dense_batch_size,
                dense_device=dense_device,
                dense_model_id=dense_model_id,
            )
            runtime_config = record.pop("_runtime_method_config", None)
            if runtime_config is not None and method_configs[method] is None:
                method_configs[method] = runtime_config
            method_records[method].append(record)

    results: dict[str, dict[str, Any]] = {}
    for method in methods:
        config = method_configs[method] or _method_config(
            method,
            seed,
            dense_backend=dense_backend,
            dense_batch_size=dense_batch_size,
            dense_device=dense_device,
            dense_model_id=dense_model_id,
        )
        method_id = config["method_id"]
        results[method] = {
            "evaluation_protocol_version": "0.1",
            "method": method_id,
            "requested_method": method,
            "method_id": method_id,
            "display_name": config["display_name"],
            "method_family": config["family"],
            "method_config": config,
            "top_k": top_k,
            "random_note": _random_note(method),
            "aggregate": _aggregate(method_records[method]),
            "tasks": method_records[method],
        }
    return results


def verify_candidate_fairness(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    by_method = {method: {task["instance_id"]: task for task in result["tasks"]} for method, result in results.items()}
    instance_ids = list(next(iter(by_method.values())).keys()) if by_method else []
    mismatches: list[dict[str, Any]] = []
    for instance_id in instance_ids:
        counts = {method: tasks[instance_id]["candidate_count"] for method, tasks in by_method.items()}
        fingerprints = {method: tasks[instance_id]["candidate_fingerprint"] for method, tasks in by_method.items()}
        if len(set(counts.values())) != 1 or len(set(fingerprints.values())) != 1:
            mismatches.append(
                {
                    "instance_id": instance_id,
                    "candidate_counts": counts,
                    "candidate_fingerprints": fingerprints,
                }
            )
    return {
        "ok": not mismatches,
        "task_count": len(instance_ids),
        "method_count": len(by_method),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
    }


def build_rank_matrix(results: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    methods = list(results)
    by_method = {method: {task["instance_id"]: task for task in result["tasks"]} for method, result in results.items()}
    rows: list[dict[str, Any]] = []
    first_method = methods[0]
    for task in results[first_method]["tasks"]:
        instance_id = task["instance_id"]
        difficulty = task.get("difficulty", {})
        row: dict[str, Any] = {
            "instance_id": instance_id,
            "repo": task["repo"],
            "gold_edit_files": task.get("gold_edit_files", []),
            "gold_edit_symbols": task.get("gold_edit_symbols", []),
            "symbol_gold_status": task.get("symbol_gold_status"),
            "explicit_file": bool(difficulty.get("explicit_file", False)),
            "explicit_symbol": bool(difficulty.get("explicit_symbol", False)),
            "multi_file": bool(difficulty.get("multi_file", False)),
            "methods": {},
        }
        for method in methods:
            method_task = by_method[method][instance_id]
            file_ranks = _gold_file_ranks(method_task.get("retrieved", []), method_task.get("gold_edit_files", []))
            method_row: dict[str, Any] = {
                "best_gold_file_rank": _best_rank(file_ranks),
                "all_gold_file_ranks": file_ranks,
            }
            if method_task.get("symbol_gold_status") == "complete":
                symbol_ranks = _gold_symbol_ranks(
                    method_task.get("retrieved", []),
                    method_task.get("gold_edit_symbols", []),
                )
                method_row["best_gold_symbol_rank"] = _best_rank(symbol_ranks)
                method_row["all_gold_symbol_ranks"] = symbol_ranks
            else:
                method_row["best_gold_symbol_rank"] = None
                method_row["all_gold_symbol_ranks"] = None
            row["methods"][method] = method_row
        rows.append(row)
    return rows


def classify_diagnostic_categories(rank_matrix: list[dict[str, Any]]) -> dict[str, list[str]]:
    categories = {
        "repocontext_wins_over_bm25": [],
        "repocontext_hurt_relative_to_bm25": [],
        "dense_wins_over_repocontext": [],
        "hybrid_wins_over_repocontext": [],
        "repocontext_unique_helpful": [],
        "all_major_method_failure": [],
    }
    for row in rank_matrix:
        bm25_hit = _hit_at_5(row, BM25_METHOD)
        dense_hit = _hit_at_5(row, DENSE_METHOD)
        hybrid_hit = _hit_at_5(row, HYBRID_METHOD)
        structure_hit = _hit_at_5(row, REPOCONTEXT_METHOD)
        instance_id = row["instance_id"]
        if structure_hit and not bm25_hit:
            categories["repocontext_wins_over_bm25"].append(instance_id)
        if bm25_hit and not structure_hit:
            categories["repocontext_hurt_relative_to_bm25"].append(instance_id)
        if dense_hit and not structure_hit:
            categories["dense_wins_over_repocontext"].append(instance_id)
        if hybrid_hit and not structure_hit:
            categories["hybrid_wins_over_repocontext"].append(instance_id)
        if structure_hit and not bm25_hit and not dense_hit and not hybrid_hit:
            categories["repocontext_unique_helpful"].append(instance_id)
        if not bm25_hit and not dense_hit and not hybrid_hit and not structure_hit:
            categories["all_major_method_failure"].append(instance_id)
    return categories


def build_difficulty_slices(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {
        method: result.get("aggregate", {}).get("difficulty_groups", {})
        for method, result in results.items()
    }


def build_failure_evidence(
    cases: list[EvaluationCase],
    results: dict[str, dict[str, Any]],
    rank_matrix: list[dict[str, Any]],
    categories: dict[str, list[str]],
) -> list[dict[str, Any]]:
    task_categories: dict[str, list[str]] = {}
    for name, ids in categories.items():
        for instance_id in ids:
            task_categories.setdefault(instance_id, []).append(name)
    rank_by_id = {row["instance_id"]: row for row in rank_matrix}
    result_by_method = {
        method: {task["instance_id"]: task for task in result["tasks"]}
        for method, result in results.items()
    }
    evidence: list[dict[str, Any]] = []
    for case in cases:
        retriever = StructureAwareRetriever(case.index)
        full_structure = retriever.retrieve(case.instance.query, top_k=len(case.index.chunks))
        full_ranks = {
            candidate_identity(result.chunk): rank
            for rank, result in enumerate(full_structure, start=1)
        }
        gold_file_set = {normalize_repo_path(path) for path in case.instance.gold_edit_files}
        gold_symbol_set = {
            (symbol.file, symbol.symbol, symbol.symbol_type)
            for symbol in case.instance.gold_edit_symbols
        }
        top_false_positives = [
            _candidate_evidence(retriever, case.instance.query, result, full_ranks[candidate_identity(result.chunk)])
            for result in full_structure
            if result.chunk.file_path not in gold_file_set and _chunk_symbol_identity(result.chunk) not in gold_symbol_set
        ][:5]
        gold_candidates = [
            _candidate_evidence(retriever, case.instance.query, result, full_ranks[candidate_identity(result.chunk)])
            for result in full_structure
            if result.chunk.file_path in gold_file_set or _chunk_symbol_identity(result.chunk) in gold_symbol_set
        ][:10]
        evidence.append(
            {
                "instance_id": case.instance.instance_id,
                "repo": case.instance.repo,
                "categories": task_categories.get(case.instance.instance_id, []),
                "query": case.instance.query,
                "gold_edit_files": list(case.instance.gold_edit_files),
                "gold_edit_symbols": [symbol.to_dict() for symbol in case.instance.gold_edit_symbols],
                "symbol_gold_status": case.instance.symbol_gold_status,
                "method_ranks": {
                    method: rank_by_id[case.instance.instance_id]["methods"][method]
                    for method in results
                },
                "method_top5": {
                    method: result_by_method[method][case.instance.instance_id]["retrieved"]
                    for method in results
                },
                "repocontext_top5": [
                    _candidate_evidence(retriever, case.instance.query, result, rank)
                    for rank, result in enumerate(full_structure[:5], start=1)
                ],
                "gold_candidate_score_decompositions": gold_candidates,
                "top_false_positive_score_decompositions": top_false_positives,
                "suspected_failure_mode": "pending",
                "human_notes": "",
            }
        )
    return evidence


def write_phase7a_artifacts(
    *,
    output_dir: str | Path,
    results: dict[str, dict[str, Any]],
    dense_audit: DenseCacheAudit,
    fairness: dict[str, Any],
    rank_matrix: list[dict[str, Any]],
    categories: dict[str, list[str]],
    difficulty_slices: dict[str, Any],
    failure_evidence: list[dict[str, Any]],
    frozen_metadata: dict[str, Any],
) -> dict[str, Path]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    artifacts = write_evaluation_artifacts(results, output / "dev30_eval")
    paths: dict[str, Path] = {f"eval_{name}": path for name, path in artifacts.items()}
    paths["dense_cache_audit"] = _write_json(output / "dense_cache_audit.json", dense_audit.to_dict())
    paths["candidate_fairness"] = _write_json(output / "candidate_fairness.json", fairness)
    paths["rank_matrix"] = _write_jsonl(output / "dev30_rank_matrix.jsonl", rank_matrix)
    paths["categories"] = _write_json(output / "diagnostic_categories.json", categories)
    paths["difficulty_slices"] = _write_json(output / "difficulty_slices.json", difficulty_slices)
    paths["failure_analysis_jsonl"] = _write_jsonl(output / "failure_analysis.jsonl", failure_evidence)
    paths["failure_analysis_md"] = _write_failure_markdown(output / "failure_analysis.md", failure_evidence, categories)
    paths["summary"] = _write_json(
        output / "summary.json",
        {
            "phase": "7A",
            "status": "diagnostic_complete",
            "frozen_metadata": frozen_metadata,
            "dense_cache_audit": {
                "dense_cache_available_tasks": dense_audit.dense_cache_available_tasks,
                "dense_cache_valid_tasks": dense_audit.dense_cache_valid_tasks,
                "cache_miss_instance_ids": dense_audit.cache_miss_instance_ids,
                "fingerprint_mismatch_instance_ids": dense_audit.fingerprint_mismatch_instance_ids,
            },
            "candidate_fairness": fairness,
            "categories": categories,
            "difficulty_slices": difficulty_slices,
            "method_aggregates": {
                method: result.get("aggregate", {})
                for method, result in results.items()
            },
            "artifacts": {name: str(path) for name, path in paths.items()},
            "frozen_components_confirmation": {
                "dataset_v1_modified": False,
                "gold_modified": False,
                "baseline_suite_v1_modified": False,
                "repocontext_weights_modified": False,
                "test90_evaluated": False,
            },
        },
    )
    return paths


def collect_frozen_metadata(
    *,
    dataset_final_dir: str | Path = "data/dataset_v1/final",
    baseline_manifest_path: str | Path = "experiments/baselines_v1_manifest.json",
) -> dict[str, Any]:
    final_dir = Path(dataset_final_dir)
    integrity = json.loads((final_dir / "integrity.json").read_text(encoding="utf-8"))
    dataset_manifest = json.loads((final_dir / "dataset_manifest.json").read_text(encoding="utf-8"))
    baseline_manifest = json.loads(Path(baseline_manifest_path).read_text(encoding="utf-8"))
    return {
        "dataset_hash": integrity["files"]["all.jsonl"]["sha256"],
        "dev_hash": integrity["files"]["dev.jsonl"]["sha256"],
        "dataset_version": dataset_manifest.get("dataset_version"),
        "dataset_schema_version": dataset_manifest.get("dataset_schema_version"),
        "baseline_suite_version": baseline_manifest.get("baseline_suite_version"),
        "baseline_suite_status": baseline_manifest.get("suite_status"),
        "evaluation_protocol_version": baseline_manifest.get("evaluation_protocol_version"),
        "git_commit": _git_output(["rev-parse", "HEAD"]),
        "git_tags_at_head": _git_output(["tag", "--points-at", "HEAD"]).splitlines(),
    }


def assert_no_test90_input(dataset_path: str | Path) -> None:
    load_dev30_dataset(dataset_path)


def _gold_file_ranks(retrieved: list[dict[str, Any]], gold_files: list[str]) -> list[dict[str, Any]]:
    ranks: list[dict[str, Any]] = []
    for gold_file in [normalize_repo_path(path) for path in gold_files]:
        rank = next((int(item["rank"]) for item in retrieved if normalize_repo_path(item.get("file")) == gold_file), None)
        ranks.append({"file": gold_file, "rank": rank})
    return ranks


def _gold_symbol_ranks(retrieved: list[dict[str, Any]], gold_symbols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ranks: list[dict[str, Any]] = []
    for symbol in gold_symbols:
        identity = (
            normalize_repo_path(symbol.get("file")),
            symbol.get("symbol"),
            symbol.get("symbol_type"),
        )
        rank = next(
            (
                int(item["rank"])
                for item in retrieved
                if (
                    normalize_repo_path(item.get("file")),
                    item.get("symbol"),
                    item.get("chunk_type"),
                )
                == identity
            ),
            None,
        )
        ranks.append({"file": identity[0], "symbol": identity[1], "symbol_type": identity[2], "rank": rank})
    return ranks


def _best_rank(ranks: list[dict[str, Any]]) -> int | None:
    values = [item["rank"] for item in ranks if item["rank"] is not None]
    return min(values) if values else None


def _hit_at_5(row: dict[str, Any], method: str) -> bool:
    rank = row["methods"][method]["best_gold_file_rank"]
    return rank is not None and rank <= 5


def _chunk_symbol_identity(chunk: Any) -> tuple[str, str, str] | None:
    if not chunk.symbol or chunk.chunk_type not in {"function", "method", "class"}:
        return None
    return (chunk.file_path, chunk.symbol, chunk.chunk_type)


def _candidate_evidence(
    retriever: StructureAwareRetriever,
    query: str,
    result: Any,
    rank: int,
) -> dict[str, Any]:
    chunk = result.chunk
    metadata = chunk.metadata or {}
    return {
        "rank": rank,
        "file": chunk.file_path,
        "symbol": chunk.symbol,
        "chunk_type": chunk.chunk_type,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "score": float(result.score),
        "score_decomposition": retriever.score_decomposition(query, chunk),
        "calls": list(metadata.get("calls", [])),
        "imports": list(metadata.get("imports", [])),
    }


def _write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def _write_failure_markdown(path: Path, rows: list[dict[str, Any]], categories: dict[str, list[str]]) -> Path:
    lines = [
        "# Phase 7A Failure Analysis",
        "",
        "Diagnostic evidence only. Suspected failure modes remain pending for human review.",
        "",
        "## Categories",
        "",
    ]
    for name, ids in categories.items():
        lines.append(f"- {name}: {len(ids)}")
    lines.extend(["", "## Tasks", ""])
    for row in rows:
        lines.append(f"### {row['instance_id']}")
        lines.append(f"- repo: {row['repo']}")
        lines.append(f"- categories: {', '.join(row['categories']) or 'none'}")
        lines.append(f"- gold files: {', '.join(row['gold_edit_files'])}")
        lines.append("- method best file ranks: " + json.dumps(
            {method: ranks["best_gold_file_rank"] for method, ranks in row["method_ranks"].items()},
            ensure_ascii=False,
            sort_keys=True,
        ))
        lines.append("- suspected_failure_mode: pending")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _git_output(args: list[str]) -> str:
    result = subprocess.run(["git", *args], text=True, capture_output=True)
    if result.returncode != 0:
        return ""
    return result.stdout.strip()
