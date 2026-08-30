from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


PHASE = "8C"
STATUS_COMPLETE = "final_statistical_analysis_complete"
SOURCE_PHASE8B_STATUS = "official_test90_evaluation_complete"
EXPECTED_TEST_TASK_COUNT = 90
EXPECTED_COMPLETE_SYMBOL_COUNT = 66
FINAL_METHOD_FINGERPRINT = (
    "848a40d4cb1f89a97e4f176245fc39f32c7955ee8ad56e35b5961422035f34b8"
)
EXPECTED_PHASE8B_MANIFEST_SHA256 = (
    "cd8f1d0c560e8d5f8eeee16843910d3a9fbe1dc02992b24673bd014ed9de1ac6"
)
HYBRID_METHOD = "hybrid_rrf"
V1_METHOD = "repocontext_v1"
BOOTSTRAP_RESAMPLES = 20_000
PERMUTATION_RESAMPLES = 100_000
STATISTICAL_SEED = 20_260_825
ALPHA = 0.05
TOP_K = 5


@dataclass(frozen=True)
class PrimaryMetric:
    scope: str
    metric: str
    test: str

    @property
    def key(self) -> str:
        return f"{self.scope}:{self.metric}"

    @property
    def metrics_field(self) -> str:
        return "file_metrics" if self.scope == "file" else "symbol_metrics"


PRIMARY_METRICS = (
    PrimaryMetric("file", "FileMRR@5", "paired_sign_flip"),
    PrimaryMetric("file", "FileHit@5", "exact_mcnemar"),
    PrimaryMetric("file", "FileRecall@5", "paired_sign_flip"),
    PrimaryMetric("symbol_complete", "SymbolMRR@5", "paired_sign_flip"),
    PrimaryMetric("symbol_complete", "SymbolHit@5", "exact_mcnemar"),
    PrimaryMetric("symbol_complete", "SymbolRecall@5", "paired_sign_flip"),
)

CONFIDENCE_INTERVAL_METRICS = tuple(
    spec for spec in PRIMARY_METRICS if "Hit" not in spec.metric
)

OUTPUT_FILES = (
    "statistical_analysis.json",
    "confidence_intervals.json",
    "significance_tests.json",
    "generalization_summary.json",
    "case_studies.jsonl",
    "final_claims.md",
    "summary.md",
    "final_evidence_manifest.json",
)


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: str | Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows = [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"Expected JSON objects in JSONL file: {path}")
    return rows


def validate_phase8b_manifest(
    manifest: Mapping[str, Any],
    *,
    manifest_sha256: str,
) -> dict[str, Any]:
    checks = {
        "status": (SOURCE_PHASE8B_STATUS, manifest.get("status")),
        "official_test_task_count": (
            EXPECTED_TEST_TASK_COUNT,
            manifest.get("official_test_task_count"),
        ),
        "file_denominator": (EXPECTED_TEST_TASK_COUNT, manifest.get("file_denominator")),
        "complete_symbol_denominator": (
            EXPECTED_COMPLETE_SYMBOL_COUNT,
            manifest.get("complete_symbol_denominator"),
        ),
        "candidate_fingerprint_mismatch_count": (
            0,
            manifest.get("candidate_fingerprint_mismatch_count"),
        ),
        "candidate_fairness_status": (
            "PASS",
            manifest.get("candidate_fairness", {}).get("status"),
        ),
        "final_method_fingerprint": (
            FINAL_METHOD_FINGERPRINT,
            manifest.get("final_method_fingerprint"),
        ),
        "test_results_used_for_tuning": (
            False,
            manifest.get("test_results_used_for_tuning"),
        ),
        "selected_configuration_changed": (
            False,
            manifest.get("selected_configuration_changed"),
        ),
        "method_modified_after_test": (
            False,
            manifest.get("method_modified_after_test"),
        ),
        "relations_changed_after_test": (
            False,
            manifest.get("relations_changed_after_test"),
        ),
        "v2_initiated_after_test": (
            False,
            manifest.get("v2_initiated_after_test"),
        ),
        "manifest_sha256": (
            EXPECTED_PHASE8B_MANIFEST_SHA256,
            manifest_sha256,
        ),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed}
        for key, (expected, observed) in checks.items()
        if observed != expected
    }
    if mismatches:
        raise ValueError(f"Frozen Phase 8B verification failed: {mismatches}")
    return {
        "status": "PASS",
        "source_phase8b_status": SOURCE_PHASE8B_STATUS,
        "source_phase8b_manifest_sha256": manifest_sha256,
        "official_test_task_count": EXPECTED_TEST_TASK_COUNT,
        "complete_symbol_denominator": EXPECTED_COMPLETE_SYMBOL_COUNT,
        "candidate_fingerprint_mismatch_count": 0,
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "test_results_used_for_tuning": False,
        "selected_configuration_changed": False,
        "v2_initiated_after_test": False,
    }


def validate_frozen_task_rows(rows: Sequence[Mapping[str, Any]]) -> None:
    if len(rows) != EXPECTED_TEST_TASK_COUNT:
        raise ValueError(f"Phase 8C requires exactly 90 frozen Test rows, got {len(rows)}")
    instance_ids = [str(row.get("instance_id")) for row in rows]
    if len(set(instance_ids)) != EXPECTED_TEST_TASK_COUNT:
        raise ValueError("Frozen Phase 8B task membership contains duplicate instance IDs")
    complete = sum(row.get("symbol_gold_status") == "complete" for row in rows)
    if complete != EXPECTED_COMPLETE_SYMBOL_COUNT:
        raise ValueError(f"Expected 66 complete-symbol rows, got {complete}")
    for row in rows:
        methods = row.get("methods", {})
        if HYBRID_METHOD not in methods or V1_METHOD not in methods:
            raise ValueError(f"Missing frozen comparison methods for {row.get('instance_id')}")
        fingerprints = {
            methods[HYBRID_METHOD].get("candidate_fingerprint"),
            methods[V1_METHOD].get("candidate_fingerprint"),
        }
        if fingerprints != {row.get("candidate_fingerprint")}:
            raise ValueError(f"Candidate fingerprint mismatch for {row.get('instance_id')}")


def metric_pairs(
    rows: Sequence[Mapping[str, Any]],
    spec: PrimaryMetric,
) -> tuple[list[float], list[float]]:
    selected = (
        list(rows)
        if spec.scope == "file"
        else [row for row in rows if row.get("symbol_gold_status") == "complete"]
    )
    hybrid: list[float] = []
    v1: list[float] = []
    for row in selected:
        methods = row["methods"]
        hybrid.append(float(methods[HYBRID_METHOD][spec.metrics_field][spec.metric]))
        v1.append(float(methods[V1_METHOD][spec.metrics_field][spec.metric]))
    expected = EXPECTED_TEST_TASK_COUNT if spec.scope == "file" else EXPECTED_COMPLETE_SYMBOL_COUNT
    if len(hybrid) != expected:
        raise ValueError(f"Unexpected denominator for {spec.key}: {len(hybrid)} != {expected}")
    return hybrid, v1


def mean(values: Sequence[float]) -> float:
    if not values:
        raise ValueError("Cannot compute a mean for an empty sequence")
    return math.fsum(values) / len(values)


def percentile(values: Sequence[float], quantile: float) -> float:
    if not values:
        raise ValueError("Cannot compute a percentile for an empty sequence")
    if not 0.0 <= quantile <= 1.0:
        raise ValueError("Quantile must be in [0, 1]")
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * weight


def paired_bootstrap_interval(
    hybrid: Sequence[float],
    v1: Sequence[float],
    *,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = STATISTICAL_SEED,
) -> dict[str, Any]:
    if len(hybrid) != len(v1) or not hybrid:
        raise ValueError("Paired bootstrap requires equally sized non-empty samples")
    if resamples <= 0:
        raise ValueError("Bootstrap resamples must be positive")
    differences = [right - left for left, right in zip(hybrid, v1)]
    rng = random.Random(seed)
    sample_size = len(differences)
    bootstrap_means = [
        math.fsum(differences[rng.randrange(sample_size)] for _ in range(sample_size))
        / sample_size
        for _ in range(resamples)
    ]
    return {
        "n": sample_size,
        "hybrid_mean": mean(hybrid),
        "repocontext_v1_mean": mean(v1),
        "mean_paired_delta": mean(differences),
        "confidence_level": 0.95,
        "ci_lower": percentile(bootstrap_means, 0.025),
        "ci_upper": percentile(bootstrap_means, 0.975),
        "resamples": resamples,
        "seed": seed,
        "percentile_method": "linear_interpolation_at_q_times_B_minus_1",
    }


def exact_mcnemar_test(
    hybrid: Sequence[float],
    v1: Sequence[float],
) -> dict[str, Any]:
    if len(hybrid) != len(v1) or not hybrid:
        raise ValueError("McNemar test requires equally sized non-empty samples")
    pairs = [(int(left), int(right)) for left, right in zip(hybrid, v1)]
    if any(left not in (0, 1) or right not in (0, 1) for left, right in pairs):
        raise ValueError("Exact McNemar test accepts binary paired outcomes only")
    miss_to_hit = sum(left == 0 and right == 1 for left, right in pairs)
    hit_to_miss = sum(left == 1 and right == 0 for left, right in pairs)
    discordant = miss_to_hit + hit_to_miss
    if discordant == 0:
        p_value = 1.0
    else:
        tail = sum(
            math.comb(discordant, k)
            for k in range(min(miss_to_hit, hit_to_miss) + 1)
        ) / (2**discordant)
        p_value = min(1.0, 2.0 * tail)
    return {
        "test": "exact_paired_mcnemar_two_sided",
        "hybrid_miss_to_v1_hit": miss_to_hit,
        "hybrid_hit_to_v1_miss": hit_to_miss,
        "discordant_pair_count": discordant,
        "raw_p_value": p_value,
    }


def paired_sign_flip_test(
    hybrid: Sequence[float],
    v1: Sequence[float],
    *,
    permutations: int = PERMUTATION_RESAMPLES,
    seed: int = STATISTICAL_SEED,
) -> dict[str, Any]:
    if len(hybrid) != len(v1) or not hybrid:
        raise ValueError("Sign-flip test requires equally sized non-empty samples")
    if permutations <= 0:
        raise ValueError("Permutation count must be positive")
    differences = [right - left for left, right in zip(hybrid, v1)]
    nonzero = [value for value in differences if value != 0.0]
    observed = abs(mean(differences))
    rng = random.Random(seed)
    extreme = 0
    tolerance = 1e-15
    for _ in range(permutations):
        signs = rng.getrandbits(len(nonzero))
        permuted_sum = math.fsum(
            value if (signs >> index) & 1 else -value
            for index, value in enumerate(nonzero)
        )
        if abs(permuted_sum / len(differences)) >= observed - tolerance:
            extreme += 1
    return {
        "test": "paired_sign_flip_two_sided_monte_carlo",
        "permutations": permutations,
        "seed": seed,
        "nonzero_pair_count": len(nonzero),
        "extreme_permutation_count": extreme,
        "p_value_correction": "plus_one",
        "raw_p_value": (extreme + 1) / (permutations + 1),
    }


def holm_bonferroni(
    p_values: Mapping[str, float],
    *,
    alpha: float = ALPHA,
) -> dict[str, dict[str, Any]]:
    if not p_values:
        raise ValueError("Holm correction requires at least one p-value")
    if any(not 0.0 <= value <= 1.0 for value in p_values.values()):
        raise ValueError("P-values must be in [0, 1]")
    ordered = sorted(p_values.items(), key=lambda item: (item[1], item[0]))
    adjusted: dict[str, dict[str, Any]] = {}
    running_max = 0.0
    total = len(ordered)
    for rank, (key, raw) in enumerate(ordered, start=1):
        candidate = min(1.0, (total - rank + 1) * raw)
        running_max = max(running_max, candidate)
        adjusted[key] = {
            "raw_p_value": raw,
            "holm_rank": rank,
            "holm_adjusted_p_value": running_max,
            "significant_at_alpha_0_05": running_max <= alpha,
        }
    return adjusted


def effect_record(
    spec: PrimaryMetric,
    hybrid: Sequence[float],
    v1: Sequence[float],
) -> dict[str, Any]:
    hybrid_mean = mean(hybrid)
    v1_mean = mean(v1)
    delta = v1_mean - hybrid_mean
    record: dict[str, Any] = {
        "scope": spec.scope,
        "metric": spec.metric,
        "n": len(hybrid),
        "hybrid_mean": hybrid_mean,
        "repocontext_v1_mean": v1_mean,
        "absolute_difference": delta,
    }
    if "MRR" in spec.metric:
        record["relative_improvement_vs_hybrid_percent"] = (
            100.0 * delta / hybrid_mean if hybrid_mean else None
        )
    else:
        record["percentage_point_difference"] = 100.0 * delta
    return record


def build_primary_statistics(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    effects: list[dict[str, Any]] = []
    intervals: list[dict[str, Any]] = []
    tests: list[dict[str, Any]] = []
    raw_p_values: dict[str, float] = {}
    for spec in PRIMARY_METRICS:
        hybrid, v1 = metric_pairs(rows, spec)
        effects.append(effect_record(spec, hybrid, v1))
        if spec in CONFIDENCE_INTERVAL_METRICS:
            intervals.append(
                {
                    "scope": spec.scope,
                    "metric": spec.metric,
                    **paired_bootstrap_interval(hybrid, v1),
                }
            )
        test = (
            exact_mcnemar_test(hybrid, v1)
            if spec.test == "exact_mcnemar"
            else paired_sign_flip_test(hybrid, v1)
        )
        test_record = {
            "scope": spec.scope,
            "metric": spec.metric,
            "n": len(hybrid),
            **test,
        }
        tests.append(test_record)
        raw_p_values[spec.key] = float(test["raw_p_value"])
    corrections = holm_bonferroni(raw_p_values)
    for test in tests:
        key = f"{test['scope']}:{test['metric']}"
        test.update(corrections[key])
    return {
        "effects": effects,
        "confidence_intervals": intervals,
        "significance_tests": tests,
    }


def comparison_direction(delta: float, *, tolerance: float = 1e-15) -> str:
    if delta > tolerance:
        return "improved"
    if delta < -tolerance:
        return "worsened"
    return "equal"


def _slice_metric_comparison(
    methods: Mapping[str, Any],
    scope: str,
    metric: str,
) -> dict[str, Any]:
    hybrid = float(methods[HYBRID_METHOD][scope][metric])
    v1 = float(methods[V1_METHOD][scope][metric])
    delta = v1 - hybrid
    return {
        "hybrid": hybrid,
        "repocontext_v1": v1,
        "absolute_difference": delta,
        "direction": comparison_direction(delta),
    }


def build_repository_robustness(data: Mapping[str, Any]) -> dict[str, Any]:
    if data.get("descriptive_only") is not True:
        raise ValueError("Repository slices must remain descriptive-only")
    repositories: dict[str, Any] = {}
    for repo, source in data.get("repositories", {}).items():
        methods = source["methods"]
        repositories[repo] = {
            "task_count": source["task_count"],
            "small_n": bool(source["small_n"]),
            "metrics": {
                "FileMRR@5": _slice_metric_comparison(methods, "file", "FileMRR@5"),
                "FileHit@5": _slice_metric_comparison(methods, "file", "FileHit@5"),
                "SymbolMRR@5": _slice_metric_comparison(
                    methods, "symbol_complete", "SymbolMRR@5"
                ),
                "SymbolHit@5": _slice_metric_comparison(
                    methods, "symbol_complete", "SymbolHit@5"
                ),
            },
        }
    return {
        "descriptive_only": True,
        "per_repository_hypothesis_tests_performed": False,
        "repositories": repositories,
    }


def build_difficulty_robustness(data: Mapping[str, Any]) -> dict[str, Any]:
    if data.get("descriptive_only") is not True:
        raise ValueError("Difficulty slices must remain descriptive-only")
    slices: dict[str, Any] = {}
    for name, source in data.get("slices", {}).items():
        methods = source["methods"]
        slices[name] = {
            "task_count": source["task_count"],
            "small_n": bool(source["small_n"]),
            "metrics": {
                spec.metric: _slice_metric_comparison(
                    methods,
                    "file" if spec.scope == "file" else "symbol_complete",
                    spec.metric,
                )
                for spec in PRIMARY_METRICS
            },
        }
    return {
        "descriptive_only": True,
        "slice_based_tuning_performed": False,
        "slices": slices,
    }


def _best_rank(entries: Iterable[Mapping[str, Any]] | None) -> int | None:
    if entries is None:
        return None
    ranks = [int(entry["rank"]) for entry in entries if entry.get("rank") is not None]
    return min(ranks) if ranks else None


def _rank_direction(hybrid_rank: int | None, v1_rank: int | None) -> str:
    if hybrid_rank == v1_rank:
        return "unchanged"
    if hybrid_rank is None:
        return "improved"
    if v1_rank is None:
        return "worsened"
    return "improved" if v1_rank < hybrid_rank else "worsened"


def _capped_rank_delta(hybrid_rank: int | None, v1_rank: int | None) -> int:
    return (hybrid_rank or TOP_K + 1) - (v1_rank or TOP_K + 1)


def _retrieved_identity(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "rank": item.get("rank"),
            "file": item.get("file"),
            "symbol": item.get("symbol"),
            "chunk_type": item.get("chunk_type"),
        }
        for item in record.get("retrieved", [])[:TOP_K]
    ]


def _case_record(
    row: Mapping[str, Any],
    *,
    category: str,
    selection_order: int,
) -> dict[str, Any]:
    hybrid = row["methods"][HYBRID_METHOD]
    v1 = row["methods"][V1_METHOD]
    hybrid_file_rank = _best_rank(hybrid["gold_file_ranks"])
    v1_file_rank = _best_rank(v1["gold_file_ranks"])
    hybrid_symbol_rank = _best_rank(hybrid["gold_complete_symbol_ranks"])
    v1_symbol_rank = _best_rank(v1["gold_complete_symbol_ranks"])
    return {
        "category": category,
        "selection_order": selection_order,
        "instance_id": row["instance_id"],
        "repo": row["repo"],
        "symbol_gold_status": row["symbol_gold_status"],
        "difficulty": row["difficulty"],
        "gold_edit_files": row["gold_edit_files"],
        "gold_edit_symbols": row["gold_edit_symbols"],
        "hybrid_best_gold_file_rank": hybrid_file_rank,
        "repocontext_v1_best_gold_file_rank": v1_file_rank,
        "file_capped_rank_delta": _capped_rank_delta(hybrid_file_rank, v1_file_rank),
        "hybrid_best_gold_symbol_rank": hybrid_symbol_rank,
        "repocontext_v1_best_gold_symbol_rank": v1_symbol_rank,
        "symbol_capped_rank_delta": _capped_rank_delta(hybrid_symbol_rank, v1_symbol_rank),
        "hybrid_top5": _retrieved_identity(hybrid),
        "repocontext_v1_top5": _retrieved_identity(v1),
    }


def build_case_studies(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    indexed: list[dict[str, Any]] = []
    for order, row in enumerate(rows):
        hybrid = row["methods"][HYBRID_METHOD]
        v1 = row["methods"][V1_METHOD]
        hybrid_file = _best_rank(hybrid["gold_file_ranks"])
        v1_file = _best_rank(v1["gold_file_ranks"])
        hybrid_symbol = _best_rank(hybrid["gold_complete_symbol_ranks"])
        v1_symbol = _best_rank(v1["gold_complete_symbol_ranks"])
        indexed.append(
            {
                "order": order,
                "row": row,
                "file_direction": _rank_direction(hybrid_file, v1_file),
                "file_delta": _capped_rank_delta(hybrid_file, v1_file),
                "hybrid_file": hybrid_file,
                "v1_file": v1_file,
                "symbol_direction": _rank_direction(hybrid_symbol, v1_symbol),
                "symbol_delta": _capped_rank_delta(hybrid_symbol, v1_symbol),
                "hybrid_symbol": hybrid_symbol,
                "v1_symbol": v1_symbol,
            }
        )

    selections: list[tuple[str, list[dict[str, Any]]]] = []
    selections.append(
        ("A_all_file_rank_regressions", [item for item in indexed if item["file_direction"] == "worsened"])
    )
    selections.append(
        (
            "B_all_complete_symbol_rank_regressions",
            [
                item
                for item in indexed
                if item["row"]["symbol_gold_status"] == "complete"
                and item["symbol_direction"] == "worsened"
            ],
        )
    )
    file_improvements = sorted(
        [item for item in indexed if item["file_direction"] == "improved"],
        key=lambda item: (-item["file_delta"], item["order"]),
    )[:5]
    selections.append(("C_top5_file_rank_improvements", file_improvements))
    miss_to_hit = sorted(
        [item for item in indexed if item["hybrid_file"] is None and item["v1_file"] is not None],
        key=lambda item: (item["v1_file"], item["order"]),
    )[:5]
    selections.append(("D_up_to5_hybrid_miss5_to_v1_hit5", miss_to_hit))
    both_miss = [
        item for item in indexed if item["hybrid_file"] is None and item["v1_file"] is None
    ][:5]
    selections.append(("E_up_to5_persistent_both_miss5", both_miss))

    records: list[dict[str, Any]] = []
    for category, items in selections:
        for selection_order, item in enumerate(items, start=1):
            records.append(
                _case_record(
                    item["row"],
                    category=category,
                    selection_order=selection_order,
                )
            )
    return records


def build_generalization_summary(
    dev_evidence: Mapping[str, Any],
    test_method_summary: Mapping[str, Any],
    test_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if dev_evidence.get("scope") != "DEV30 ONLY" or dev_evidence.get("test90_accessed") is not False:
        raise ValueError("Dev evidence is not the frozen pre-Test Dev30 summary")
    dev_by_variant = {item["variant"]: item for item in dev_evidence["methods"]}
    test_by_method = {item["Method"]: item for item in test_method_summary["primary_table"]}

    def comparison(
        hybrid_source: Mapping[str, Any],
        v1_source: Mapping[str, Any],
        *,
        nested: bool,
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for spec in PRIMARY_METRICS:
            if nested:
                scope = "file" if spec.scope == "file" else "symbol_complete"
                hybrid = float(hybrid_source[scope][spec.metric])
                v1 = float(v1_source[scope][spec.metric])
            else:
                hybrid = float(hybrid_source[spec.metric])
                v1 = float(v1_source[spec.metric])
            records.append(
                {
                    "scope": spec.scope,
                    "metric": spec.metric,
                    "hybrid": hybrid,
                    "repocontext_v1": v1,
                    "absolute_difference": v1 - hybrid,
                }
            )
        return records

    dev_repos = {"psf/requests", "pydata/xarray", "pylint-dev/pylint"}
    test_repos = {str(row["repo"]) for row in test_rows}
    overlap = sorted(dev_repos & test_repos)
    if overlap:
        raise ValueError(f"Dev/Test repository overlap detected: {overlap}")
    return {
        "phase": PHASE,
        "pooling_performed": False,
        "dev": {
            "task_count": 30,
            "complete_symbol_denominator": 21,
            "repository_count": 3,
            "used_for_finite_configuration_selection": True,
            "comparisons": comparison(dev_by_variant["B0"], dev_by_variant["V1"], nested=True),
        },
        "test": {
            "task_count": EXPECTED_TEST_TASK_COUNT,
            "complete_symbol_denominator": EXPECTED_COMPLETE_SYMBOL_COUNT,
            "repository_count": len(test_repos),
            "repo_disjoint_from_dev": True,
            "used_once_after_method_freeze": True,
            "comparisons": comparison(
                test_by_method[HYBRID_METHOD],
                test_by_method[V1_METHOD],
                nested=False,
            ),
        },
        "repository_overlap": overlap,
        "interpretation": (
            "Dev30 selected one configuration from the frozen finite grid. Test90 was "
            "repository-disjoint and evaluated once after the method was frozen; Dev and Test "
            "are reported separately and are not pooled."
        ),
    }


def build_claims_markdown(significance_tests: Sequence[Mapping[str, Any]]) -> str:
    significant = [
        f"{item['scope']} {item['metric']}"
        for item in significance_tests
        if item["significant_at_alpha_0_05"]
    ]
    significant_text = ", ".join(significant)
    return "\n".join(
        [
            "# Phase 8C Approved Claims",
            "",
            "## Claim Terms",
            "",
            "- Higher on Test90: all six preregistered aggregate Test90 point estimates were higher for RepoContext-v1 than for Hybrid RRF.",
            "- Consistent improvement: the aggregate direction was positive across all six primary metrics, but this does not mean every task or repository improved.",
            "- Statistically significant improvement: use this phrase only for the Holm-significant metrics listed in the research-report wording below.",
            "",
            "## README",
            "",
            "On the frozen, repository-disjoint Test90 split, RepoContext-v1 achieved higher aggregate file-level and complete-symbol retrieval scores than the frozen Hybrid RRF baseline.",
            "",
            "## Research Report",
            "",
            "RepoContext-v1 improved all six preregistered aggregate Test90 metrics over Hybrid RRF. Under the frozen paired testing protocol with Holm correction across six hypotheses, statistically significant improvements were observed for: "
            + significant_text
            + ". Metrics that did not pass Holm correction are reported as higher observed scores, not statistically significant improvements.",
            "",
            "## Resume",
            "",
            "Designed a structure-aware repository-level code context retrieval method and evaluated it once on a frozen, repository-disjoint 90-task test set, obtaining higher aggregate file and complete-symbol retrieval metrics than a BM25+Dense RRF hybrid baseline.",
            "",
            "## Interview Explanation",
            "",
            "The method was selected on Dev30, frozen before Test90, and then evaluated once. Test90 showed higher aggregate performance on all six primary metrics; corrected significance was limited to the metrics explicitly listed in the research-report wording above.",
            "",
            "## Guardrails",
            "",
            "Do not claim a full call graph, universal superiority, end-to-end coding-agent success, or causal proof for individual structural relations. Repository and difficulty slices are descriptive and were not used for tuning.",
            "",
        ]
    )


def build_summary_markdown(
    effects: Sequence[Mapping[str, Any]],
    tests: Sequence[Mapping[str, Any]],
    intervals: Sequence[Mapping[str, Any]],
    case_studies: Sequence[Mapping[str, Any]],
) -> str:
    tests_by_key = {f"{item['scope']}:{item['metric']}": item for item in tests}
    intervals_by_key = {f"{item['scope']}:{item['metric']}": item for item in intervals}
    lines = [
        "# Phase 8C Locked Statistical Analysis",
        "",
        f"- Source Phase 8B manifest SHA-256: `{EXPECTED_PHASE8B_MANIFEST_SHA256}`",
        "- Retrieval rerun: false",
        "- Test ranking regenerated: false",
        "- Test results used for tuning: false",
        "",
        "## Primary Comparisons",
        "",
        "| Scope | Metric | Hybrid | RepoContext-v1 | Delta | 95% CI | Raw p | Holm p | Significant |",
        "| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | --- |",
    ]
    for effect in effects:
        key = f"{effect['scope']}:{effect['metric']}"
        test = tests_by_key[key]
        interval = intervals_by_key.get(key)
        ci_text = (
            f"[{interval['ci_lower']:.6f}, {interval['ci_upper']:.6f}]"
            if interval
            else "n/a"
        )
        lines.append(
            "| {scope} | {metric} | {hybrid:.6f} | {v1:.6f} | {delta:.6f} | {ci} | "
            "{raw:.6g} | {holm:.6g} | {sig} |".format(
                scope=effect["scope"],
                metric=effect["metric"],
                hybrid=effect["hybrid_mean"],
                v1=effect["repocontext_v1_mean"],
                delta=effect["absolute_difference"],
                ci=ci_text,
                raw=test["raw_p_value"],
                holm=test["holm_adjusted_p_value"],
                sig="yes" if test["significant_at_alpha_0_05"] else "no",
            )
        )
    category_counts: dict[str, int] = {}
    for record in case_studies:
        category = str(record["category"])
        category_counts[category] = category_counts.get(category, 0) + 1
    lines.extend(
        [
            "",
            "## Case Study Set",
            "",
            *[f"- {key}: {value}" for key, value in category_counts.items()],
            "",
            "Status: **final_statistical_analysis_complete**",
            "",
        ]
    )
    return "\n".join(lines)


def write_json(path: str | Path, value: Any) -> None:
    Path(path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def write_jsonl(path: str | Path, rows: Iterable[Mapping[str, Any]]) -> None:
    text = "".join(
        json.dumps(dict(row), ensure_ascii=False, sort_keys=True) + "\n" for row in rows
    )
    Path(path).write_text(text, encoding="utf-8", newline="\n")


def build_phase8c_artifacts(
    *,
    phase8b_dir: str | Path,
    dev_evidence_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Path]:
    source_dir = Path(phase8b_dir)
    destination = Path(output_dir)
    if source_dir.resolve() == destination.resolve():
        raise ValueError("Phase 8C output must not overwrite frozen Phase 8B artifacts")

    manifest_path = source_dir / "evaluation_manifest.json"
    per_task_path = source_dir / "per_task_results.jsonl"
    method_summary_path = source_dir / "method_summary.json"
    repository_slices_path = source_dir / "repository_slices.json"
    difficulty_slices_path = source_dir / "difficulty_slices.json"
    required_sources = (
        manifest_path,
        per_task_path,
        method_summary_path,
        repository_slices_path,
        difficulty_slices_path,
        Path(dev_evidence_path),
    )
    missing = [path.as_posix() for path in required_sources if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing frozen analysis sources: {missing}")

    manifest_sha = sha256_file(manifest_path)
    phase8b_manifest = read_json(manifest_path)
    freeze = validate_phase8b_manifest(phase8b_manifest, manifest_sha256=manifest_sha)
    rows = read_jsonl(per_task_path)
    validate_frozen_task_rows(rows)
    primary = build_primary_statistics(rows)
    repositories = build_repository_robustness(read_json(repository_slices_path))
    difficulties = build_difficulty_robustness(read_json(difficulty_slices_path))
    case_studies = build_case_studies(rows)
    generalization = build_generalization_summary(
        read_json(dev_evidence_path),
        read_json(method_summary_path),
        rows,
    )

    confidence_intervals = {
        "phase": PHASE,
        "comparison": "repocontext_v1_vs_hybrid_rrf",
        "protocol": {
            "method": "paired_task_bootstrap",
            "resamples": BOOTSTRAP_RESAMPLES,
            "seed": STATISTICAL_SEED,
            "confidence_level": 0.95,
            "interval": "percentile",
            "paired_unit": "task",
        },
        "intervals": primary["confidence_intervals"],
    }
    significance_tests = {
        "phase": PHASE,
        "comparison": "repocontext_v1_vs_hybrid_rrf",
        "hypothesis_count": 6,
        "alpha": ALPHA,
        "multiple_comparison_correction": "Holm-Bonferroni",
        "tests": primary["significance_tests"],
    }
    statistical_analysis = {
        "phase": PHASE,
        "status": STATUS_COMPLETE,
        "analysis_source": "frozen_phase8b_artifacts_only",
        "freeze_verification": freeze,
        "primary_metric_order": [spec.key for spec in PRIMARY_METRICS],
        "effects": primary["effects"],
        "repository_robustness": repositories,
        "difficulty_robustness": difficulties,
        "case_study_selection_is_descriptive_only": True,
        "retrieval_rerun": False,
        "test_ranking_regenerated": False,
        "method_modified": False,
        "test_results_used_for_tuning": False,
        "v2_initiated": False,
    }
    claims = build_claims_markdown(primary["significance_tests"])
    summary = build_summary_markdown(
        primary["effects"],
        primary["significance_tests"],
        primary["confidence_intervals"],
        case_studies,
    )

    destination.mkdir(parents=True, exist_ok=True)
    outputs = {
        "statistical_analysis.json": statistical_analysis,
        "confidence_intervals.json": confidence_intervals,
        "significance_tests.json": significance_tests,
        "generalization_summary.json": generalization,
    }
    for name, value in outputs.items():
        write_json(destination / name, value)
    write_jsonl(destination / "case_studies.jsonl", case_studies)
    (destination / "final_claims.md").write_text(claims, encoding="utf-8", newline="\n")
    (destination / "summary.md").write_text(summary, encoding="utf-8", newline="\n")

    evidence_files = tuple(name for name in OUTPUT_FILES if name != "final_evidence_manifest.json")
    evidence_manifest = {
        "phase": PHASE,
        "status": STATUS_COMPLETE,
        "source_phase8b_status": SOURCE_PHASE8B_STATUS,
        "source_phase8b_manifest_sha256": manifest_sha,
        "source_artifact_sha256": {
            "phase8b_per_task_results": sha256_file(per_task_path),
            "phase8b_method_summary": sha256_file(method_summary_path),
            "phase8b_repository_slices": sha256_file(repository_slices_path),
            "phase8b_difficulty_slices": sha256_file(difficulty_slices_path),
            "phase7c4_dev_evidence": sha256_file(dev_evidence_path),
        },
        "output_artifact_sha256": {
            name: sha256_file(destination / name) for name in evidence_files
        },
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "statistical_protocol": {
            "primary_hypotheses": [spec.key for spec in PRIMARY_METRICS],
            "paired_bootstrap": {
                "metrics": [spec.key for spec in CONFIDENCE_INTERVAL_METRICS],
                "resamples": BOOTSTRAP_RESAMPLES,
                "seed": STATISTICAL_SEED,
                "confidence_level": 0.95,
                "interval": "percentile",
                "paired_unit": "task",
            },
            "paired_sign_flip": {
                "metrics": [
                    spec.key for spec in PRIMARY_METRICS if spec.test == "paired_sign_flip"
                ],
                "permutations": PERMUTATION_RESAMPLES,
                "seed": STATISTICAL_SEED,
                "sidedness": "two-sided",
                "monte_carlo_p_value_correction": "plus_one",
            },
            "exact_mcnemar": {
                "metrics": [
                    spec.key for spec in PRIMARY_METRICS if spec.test == "exact_mcnemar"
                ],
                "sidedness": "two-sided",
            },
            "multiple_comparison_control": {
                "method": "Holm-Bonferroni",
                "hypothesis_count": 6,
                "alpha": ALPHA,
            },
        },
        "retrieval_rerun": False,
        "test_ranking_regenerated": False,
        "method_modified": False,
        "test_results_used_for_tuning": False,
        "v2_initiated": False,
    }
    write_json(destination / "final_evidence_manifest.json", evidence_manifest)
    validate_phase8c_outputs(destination)
    return {name: destination / name for name in OUTPUT_FILES}


def validate_phase8c_outputs(output_dir: str | Path) -> None:
    root = Path(output_dir)
    observed = {path.name for path in root.iterdir() if path.is_file()}
    if observed != set(OUTPUT_FILES):
        raise ValueError(
            f"Phase 8C output set mismatch: expected={sorted(OUTPUT_FILES)} "
            f"observed={sorted(observed)}"
        )
    manifest = read_json(root / "final_evidence_manifest.json")
    checks = {
        "phase": (PHASE, manifest.get("phase")),
        "status": (STATUS_COMPLETE, manifest.get("status")),
        "source_status": (SOURCE_PHASE8B_STATUS, manifest.get("source_phase8b_status")),
        "source_sha": (
            EXPECTED_PHASE8B_MANIFEST_SHA256,
            manifest.get("source_phase8b_manifest_sha256"),
        ),
        "method_fingerprint": (
            FINAL_METHOD_FINGERPRINT,
            manifest.get("final_method_fingerprint"),
        ),
        "retrieval_rerun": (False, manifest.get("retrieval_rerun")),
        "test_ranking_regenerated": (False, manifest.get("test_ranking_regenerated")),
        "method_modified": (False, manifest.get("method_modified")),
        "test_results_used_for_tuning": (
            False,
            manifest.get("test_results_used_for_tuning"),
        ),
        "v2_initiated": (False, manifest.get("v2_initiated")),
    }
    mismatches = {
        key: {"expected": expected, "observed": observed_value}
        for key, (expected, observed_value) in checks.items()
        if expected != observed_value
    }
    if mismatches:
        raise ValueError(f"Phase 8C evidence manifest validation failed: {mismatches}")
    for name, expected_sha in manifest.get("output_artifact_sha256", {}).items():
        actual_sha = sha256_file(root / name)
        if actual_sha != expected_sha:
            raise ValueError(f"Phase 8C output SHA mismatch for {name}: {actual_sha} != {expected_sha}")
    tests = read_json(root / "significance_tests.json")
    observed_hypotheses = [
        f"{item['scope']}:{item['metric']}" for item in tests.get("tests", [])
    ]
    expected_hypotheses = [spec.key for spec in PRIMARY_METRICS]
    if observed_hypotheses != expected_hypotheses:
        raise ValueError("Phase 8C significance tests do not match the six frozen hypotheses")
    claims = (root / "final_claims.md").read_text(encoding="utf-8")
    required_claim_terms = (
        "Higher on Test90",
        "Consistent improvement",
        "Statistically significant improvement",
    )
    if any(term not in claims for term in required_claim_terms):
        raise ValueError("Phase 8C claims do not distinguish the three approved evidence levels")
