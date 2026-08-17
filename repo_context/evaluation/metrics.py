from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from repo_context.dataset.schema import GOLD_SYMBOL_TYPES, GoldSymbol, normalize_repo_path

DEFAULT_KS = (1, 3, 5)
MRR_K = 5


@dataclass(frozen=True)
class RetrievedChunk:
    file_path: str
    symbol: str
    chunk_type: str
    start_line: int
    end_line: int
    score: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "file_path", normalize_repo_path(self.file_path))

    @property
    def file_identity(self) -> str:
        return self.file_path

    @property
    def symbol_identity(self) -> tuple[str, str, str] | None:
        if self.chunk_type not in GOLD_SYMBOL_TYPES:
            return None
        if not self.symbol:
            return None
        return (self.file_path, self.symbol, self.chunk_type)


def compute_file_metrics(
    retrieved: list[RetrievedChunk],
    gold_files: list[str],
    ks: tuple[int, ...] = DEFAULT_KS,
    mrr_k: int = MRR_K,
) -> dict[str, float]:
    gold = set(_normalize_paths(gold_files))
    metrics: dict[str, float] = {}
    for k in ks:
        top_k = retrieved[:k]
        retrieved_gold = {item.file_identity for item in top_k if item.file_identity in gold}
        metrics[f"FileHit@{k}"] = 1.0 if retrieved_gold else 0.0
        metrics[f"FileRecall@{k}"] = len(retrieved_gold) / len(gold) if gold else 0.0
    metrics[f"FileMRR@{mrr_k}"] = _first_rank_reciprocal(
        [item.file_identity in gold for item in retrieved[:mrr_k]]
    )
    return metrics


def compute_symbol_metrics(
    retrieved: list[RetrievedChunk],
    gold_symbols: list[GoldSymbol],
    ks: tuple[int, ...] = DEFAULT_KS,
    mrr_k: int = MRR_K,
) -> dict[str, float]:
    gold = {_gold_symbol_identity(symbol) for symbol in gold_symbols}
    metrics: dict[str, float] = {}
    for k in ks:
        top_k = retrieved[:k]
        retrieved_gold = {
            identity for item in top_k if (identity := item.symbol_identity) is not None and identity in gold
        }
        metrics[f"SymbolHit@{k}"] = 1.0 if retrieved_gold else 0.0
        metrics[f"SymbolRecall@{k}"] = len(retrieved_gold) / len(gold) if gold else 0.0
    metrics[f"SymbolMRR@{mrr_k}"] = _first_rank_reciprocal(
        [
            (identity := item.symbol_identity) is not None and identity in gold
            for item in retrieved[:mrr_k]
        ]
    )
    return metrics


def candidate_fingerprint(candidates: list[Any]) -> str:
    identities = sorted(_candidate_identity(candidate) for candidate in candidates)
    payload = "\n".join("\t".join(str(part) for part in identity) for identity in identities)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_candidate_file_coverage(candidates: list[Any], gold_files: list[str]) -> dict[str, Any]:
    gold = set(_normalize_paths(gold_files))
    candidate_files = {normalize_repo_path(candidate.file_path) for candidate in candidates}
    covered = sorted(gold & candidate_files)
    missing = sorted(gold - candidate_files)
    coverage = len(covered) / len(gold) if gold else None
    complete = len(missing) == 0 if gold else None
    return {
        "gold_file_count": len(gold),
        "candidate_covered_gold_file_count": len(covered),
        "candidate_file_coverage": coverage,
        "file_candidate_coverage_complete": complete,
        "missing_gold_files": missing,
    }


def compute_candidate_symbol_coverage(candidates: list[Any], gold_symbols: list[GoldSymbol]) -> dict[str, Any]:
    gold = {_gold_symbol_identity(symbol) for symbol in gold_symbols}
    candidate_symbols = {
        identity
        for candidate in candidates
        if (identity := _candidate_symbol_identity(candidate)) is not None
    }
    covered = sorted(gold & candidate_symbols)
    missing = sorted(gold - candidate_symbols)
    coverage = len(covered) / len(gold) if gold else None
    complete = len(missing) == 0 if gold else None
    return {
        "gold_symbol_count": len(gold),
        "candidate_covered_gold_symbol_count": len(covered),
        "candidate_symbol_coverage": coverage,
        "symbol_candidate_coverage_complete": complete,
        "missing_gold_symbols": [
            {"file": file_path, "symbol": symbol, "symbol_type": symbol_type}
            for file_path, symbol, symbol_type in missing
        ],
    }


def aggregate_evaluation_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    file_records = [record for record in records if record.get("gold_edit_files")]
    complete_records = [record for record in records if record.get("symbol_gold_status") == "complete"]
    partial_records = [record for record in records if record.get("symbol_gold_status") == "partial"]
    unavailable_records = [record for record in records if record.get("symbol_gold_status") == "unavailable"]

    return {
        "task_count": len(records),
        "file": {
            "task_count": len(file_records),
            **_macro_average([record["file_metrics"] for record in file_records]),
        },
        "symbol_complete": {
            "task_count": len(complete_records),
            **_macro_average([record["symbol_metrics"] for record in complete_records]),
        },
        "symbol_partial": {
            "task_count": len(partial_records),
        },
        "symbol_unavailable": {
            "task_count": len(unavailable_records),
        },
        "candidate_coverage": _candidate_coverage_summary(records),
        "difficulty_groups": _difficulty_groups(records),
    }


def _candidate_coverage_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    file_records = [record for record in records if record.get("candidate_file_coverage", {}).get("gold_file_count", 0) > 0]
    complete_records = [record for record in records if record.get("symbol_gold_status") == "complete"]
    partial_records = [record for record in records if record.get("symbol_gold_status") == "partial"]
    unavailable_records = [record for record in records if record.get("symbol_gold_status") == "unavailable"]
    return {
        "file": _coverage_bucket(
            file_records,
            "candidate_file_coverage",
            "file_candidate_coverage_complete",
            "candidate_file_coverage",
        ),
        "symbol_complete": _coverage_bucket(
            complete_records,
            "candidate_symbol_coverage",
            "symbol_candidate_coverage_complete",
            "candidate_symbol_coverage",
        ),
        "symbol_partial": _coverage_bucket(
            partial_records,
            "candidate_symbol_coverage",
            "symbol_candidate_coverage_complete",
            "candidate_symbol_coverage",
        ),
        "symbol_unavailable": _coverage_bucket(
            unavailable_records,
            "candidate_symbol_coverage",
            "symbol_candidate_coverage_complete",
            "candidate_symbol_coverage",
        ),
    }


def _coverage_bucket(
    records: list[dict[str, Any]],
    coverage_key: str,
    complete_key: str,
    value_key: str,
) -> dict[str, Any]:
    values = [
        record.get(coverage_key, {}).get(value_key)
        for record in records
        if record.get(coverage_key, {}).get(value_key) is not None
    ]
    applicable = [
        record for record in records if record.get(coverage_key, {}).get(value_key) is not None
    ]
    fully_covered = [record for record in applicable if record.get(coverage_key, {}).get(complete_key) is True]
    return {
        "task_count": len(records),
        "applicable_task_count": len(applicable),
        "fully_covered_tasks": len(fully_covered),
        "incomplete_tasks": len(applicable) - len(fully_covered),
        "mean_coverage": sum(values) / len(values) if values else None,
    }


def _difficulty_groups(records: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, Any] = {}
    for field in ("explicit_file", "explicit_symbol", "multi_file"):
        for value in (True, False):
            name = f"{field}_{str(value).lower()}"
            group_records = [
                record for record in records if bool(record.get("difficulty", {}).get(field, False)) is value
            ]
            complete_records = [
                record for record in group_records if record.get("symbol_gold_status") == "complete"
            ]
            groups[name] = {
                "task_count": len(group_records),
                "file": {
                    "task_count": len([record for record in group_records if record.get("gold_edit_files")]),
                    **_macro_average(
                        [
                            record["file_metrics"]
                            for record in group_records
                            if record.get("gold_edit_files")
                        ]
                    ),
                },
                "symbol_complete": {
                    "task_count": len(complete_records),
                    **_macro_average([record["symbol_metrics"] for record in complete_records]),
                },
            }
    return groups


def _macro_average(metrics: list[dict[str, float]]) -> dict[str, float]:
    if not metrics:
        return {}
    keys = sorted({key for item in metrics for key in item})
    return {key: sum(item.get(key, 0.0) for item in metrics) / len(metrics) for key in keys}


def _normalize_paths(paths: list[str]) -> list[str]:
    return [normalize_repo_path(path) for path in paths if normalize_repo_path(path)]


def _gold_symbol_identity(symbol: GoldSymbol) -> tuple[str, str, str]:
    return (normalize_repo_path(symbol.file), symbol.symbol, symbol.symbol_type)


def _candidate_symbol_identity(candidate: Any) -> tuple[str, str, str] | None:
    chunk_type = getattr(candidate, "chunk_type", "")
    symbol = getattr(candidate, "symbol", "")
    if chunk_type not in GOLD_SYMBOL_TYPES or not symbol:
        return None
    return (normalize_repo_path(getattr(candidate, "file_path", "")), symbol, chunk_type)


def _candidate_identity(candidate: Any) -> tuple[str, str, str, int, int]:
    return (
        normalize_repo_path(getattr(candidate, "file_path", "")),
        getattr(candidate, "symbol", ""),
        getattr(candidate, "chunk_type", ""),
        int(getattr(candidate, "start_line", 0)),
        int(getattr(candidate, "end_line", 0)),
    )


def _first_rank_reciprocal(matches: list[bool]) -> float:
    for rank, matched in enumerate(matches, start=1):
        if matched:
            return 1.0 / rank
    return 0.0
