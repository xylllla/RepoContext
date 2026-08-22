from __future__ import annotations

import ast
import hashlib
import math
from collections import Counter
from dataclasses import dataclass
from itertools import product
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from repo_context.dataset.schema import normalize_repo_path

FAILURE_LABELS = {
    "F1 lexical_structural_entanglement",
    "F2 missing_structural_propagation",
    "F3 candidate_role_confusion",
    "F4 signal_scale_imbalance",
    "F5 indirect_cross_structural_localization",
}
CONFIDENCE_LEVELS = {"high", "medium", "low"}
SIGNALS = (
    "bm25",
    "path",
    "symbol",
    "call",
    "import",
    "dependency",
    "compact_bonus",
    "type_prior_effect",
)
STRUCTURAL_RELATIONS = ("call", "reverse_call", "import_module", "same_owner", "same_file")
STRUCTURAL_DENOMINATOR = 5
PHASE7C_K_SEED_VALUES = (10, 20)
PHASE7C_LAMBDA_STRUCT_VALUES = (0.25, 0.5)
PHASE7C_LAMBDA_ROLE_VALUES = (0.1, 0.2)
ABLATION_VARIANTS = (
    "B0",
    "V1-A",
    "V1-B",
    "V1",
    "V1-call",
    "V1-reverse-call",
    "V1-import",
    "V1-owner",
    "V1-same-file",
)

TEST_DIR_NAMES = {"test", "tests", "testing"}
SUPPORT_DIR_NAMES = {
    "bench",
    "benchmark",
    "benchmarks",
    "doc",
    "docs",
    "documentation",
    "example",
    "examples",
    "scripts",
    "tools",
}
SUPPORT_FILE_NAMES = {
    "authors",
    "changelog",
    "code_of_conduct.md",
    "contributing.md",
    "help.py",
    "license",
    "license.md",
    "manifest.in",
    "pyproject.toml",
    "print_versions.py",
    "readme",
    "readme.md",
    "setup.cfg",
    "setup.py",
    "tox.ini",
}


@dataclass(frozen=True)
class TrueCallEvidence:
    basename: str
    qualifier: str | None
    line: int


@dataclass(frozen=True)
class RelationCandidate:
    candidate_id: str
    file_path: str
    basename: str
    kind: str = "function"
    owner: str | None = None
    module: str | None = None
    formal: bool = True


def extract_true_call_evidence(source: str) -> list[TrueCallEvidence]:
    """Extract v1-only call evidence from ast.Call.func nodes."""
    tree = ast.parse(source)
    evidence: list[TrueCallEvidence] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            evidence.append(TrueCallEvidence(basename=func.id, qualifier=None, line=node.lineno))
        elif isinstance(func, ast.Attribute):
            evidence.append(
                TrueCallEvidence(
                    basename=func.attr,
                    qualifier=_attribute_qualifier(func.value),
                    line=node.lineno,
                )
            )
    return evidence


def resolve_conservative_call(
    caller: RelationCandidate,
    call: TrueCallEvidence,
    candidates: Iterable[RelationCandidate],
    *,
    imported_modules: Iterable[str] = (),
) -> RelationCandidate | None:
    """Apply the frozen same-owner, same-file, imported-module priority."""
    caller_path = normalize_repo_path(caller.file_path)
    eligible = [
        candidate
        for candidate in candidates
        if candidate.formal
        and candidate.candidate_id != caller.candidate_id
        and candidate.basename == call.basename
    ]

    if caller.owner:
        same_owner = [
            candidate
            for candidate in eligible
            if normalize_repo_path(candidate.file_path) == caller_path
            and candidate.owner == caller.owner
            and candidate.kind == "method"
        ]
        if len(same_owner) == 1:
            return same_owner[0]

    same_file = [
        candidate
        for candidate in eligible
        if normalize_repo_path(candidate.file_path) == caller_path
    ]
    if len(same_file) == 1:
        return same_file[0]

    local_modules = set(imported_modules)
    imported = [candidate for candidate in eligible if candidate.module in local_modules]
    if len(imported) == 1:
        return imported[0]
    return None


def invert_accepted_call_edges(edges: Iterable[tuple[str, str]]) -> set[tuple[str, str]]:
    return {(target, source) for source, target in edges if source != target}


def relation_support(
    candidate_id: str,
    seed_scores: dict[str, float],
    edges: Iterable[tuple[str, str]],
) -> float:
    accepted_edges = {(source, target) for source, target in edges if source != target}
    out_degrees = Counter(source for source, _ in accepted_edges)
    value = sum(
        seed_scores[source] / max(1, out_degrees[source])
        for source, target in accepted_edges
        if target == candidate_id and source in seed_scores
    )
    return _clip_unit(value)


def fixed_denominator_structural_support(
    candidate_id: str,
    seed_scores: dict[str, float],
    relation_edges: dict[str, Iterable[tuple[str, str]]],
    *,
    disabled_relations: Iterable[str] = (),
) -> tuple[float, dict[str, float]]:
    disabled = set(disabled_relations)
    unknown = (set(relation_edges) | disabled) - set(STRUCTURAL_RELATIONS)
    if unknown:
        raise ValueError(f"Unknown structural relations: {sorted(unknown)}")
    supports = {
        relation: 0.0
        if relation in disabled
        else relation_support(candidate_id, seed_scores, relation_edges.get(relation, ()))
        for relation in STRUCTURAL_RELATIONS
    }
    return sum(supports.values()) / STRUCTURAL_DENOMINATOR, supports


def gated_role_contribution(
    *,
    seed_norm: float,
    structural_support: float,
    role_signal: float,
    lambda_role: float,
) -> float:
    active = seed_norm > 0.0 or structural_support > 0.0
    return lambda_role * role_signal if active else 0.0


def phase7c_grid() -> list[dict[str, float | int]]:
    return [
        {"K_seed": k_seed, "lambda_struct": lambda_struct, "lambda_role": lambda_role}
        for k_seed, lambda_struct, lambda_role in product(
            PHASE7C_K_SEED_VALUES,
            PHASE7C_LAMBDA_STRUCT_VALUES,
            PHASE7C_LAMBDA_ROLE_VALUES,
        )
    ]


def frozen_ablation_semantics(
    variant: str,
    selected_parameters: dict[str, float | int],
) -> dict[str, Any]:
    if variant not in ABLATION_VARIANTS:
        raise ValueError(f"Unknown ablation variant: {variant}")
    relation_by_ablation = {
        "V1-call": "call",
        "V1-reverse-call": "reverse_call",
        "V1-import": "import_module",
        "V1-owner": "same_owner",
        "V1-same-file": "same_file",
    }
    structural_enabled = variant not in {"B0", "V1-A"}
    role_enabled = variant not in {"B0", "V1-B"}
    if not structural_enabled:
        disabled_relations = list(STRUCTURAL_RELATIONS)
    else:
        disabled = relation_by_ablation.get(variant)
        disabled_relations = [disabled] if disabled else []
    return {
        "variant": variant,
        "selected_parameters": dict(selected_parameters),
        "structural_enabled": structural_enabled,
        "role_enabled": role_enabled,
        "disabled_relations": disabled_relations,
        "ablation_specific_retuning": False,
    }


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_evidence_manifest(
    phase7a_root: str | Path,
    core_relative_paths: Iterable[str],
    *,
    workspace_root: str | Path = ".",
) -> dict[str, Any]:
    root = Path(phase7a_root)
    workspace = Path(workspace_root).resolve()
    files: dict[str, dict[str, Any]] = {}
    for relative in sorted(set(core_relative_paths)):
        path = root / relative
        if not path.is_file():
            raise FileNotFoundError(f"Missing Phase 7A evidence artifact: {path}")
        resolved = path.resolve()
        try:
            display_path = resolved.relative_to(workspace).as_posix()
        except ValueError:
            display_path = resolved.as_posix()
        files[display_path] = {
            "sha256": sha256_file(path),
            "size_bytes": path.stat().st_size,
        }
    return {
        "phase": "7B",
        "source_phase": "7A",
        "status": "frozen",
        "hash_algorithm": "sha256",
        "file_count": len(files),
        "files": files,
    }


def descriptive_statistics(values: Iterable[float]) -> dict[str, float | int]:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        raise ValueError("descriptive_statistics requires at least one value")
    return {
        "count": len(ordered),
        "mean": sum(ordered) / len(ordered),
        "median": _percentile(ordered, 0.50),
        "p25": _percentile(ordered, 0.25),
        "p75": _percentile(ordered, 0.75),
        "max": ordered[-1],
    }


def build_signal_scale_audit(failure_rows: list[dict[str, Any]]) -> dict[str, Any]:
    groups = {
        "gold_candidates": "gold_candidate_score_decompositions",
        "top_false_positives": "top_false_positive_score_decompositions",
    }
    output: dict[str, Any] = {
        "phase": "7B",
        "source": "data/phase7a/failure_analysis.jsonl",
        "sampling_unit": "recorded candidate occurrence per Dev30 task",
        "percentile_method": "linear interpolation at (n - 1) * p",
        "groups": {},
    }
    for group_name, field_name in groups.items():
        candidates = [candidate for row in failure_rows for candidate in row.get(field_name, [])]
        values: dict[str, list[float]] = {signal: [] for signal in SIGNALS}
        for candidate in candidates:
            decomposition = candidate["score_decomposition"]
            for signal in SIGNALS:
                if signal == "type_prior_effect":
                    value = decomposition["pre_prior_score"] * (decomposition["type_prior"] - 1.0)
                else:
                    value = decomposition[signal]
                values[signal].append(float(value))
        output["groups"][group_name] = {
            "candidate_count": len(candidates),
            "statistics": {
                signal: descriptive_statistics(signal_values)
                for signal, signal_values in values.items()
            },
        }
    return output


def classify_candidate_role(file_path: str) -> str:
    normalized = normalize_repo_path(file_path).lower()
    pure_path = PurePosixPath(normalized)
    parts = pure_path.parts
    name = pure_path.name

    if (
        any(part in TEST_DIR_NAMES for part in parts[:-1])
        or name == "conftest.py"
        or name.startswith("test_")
        or name.endswith("_test.py")
    ):
        return "test"
    if any(part in SUPPORT_DIR_NAMES for part in parts[:-1]) or name in SUPPORT_FILE_NAMES:
        return "other/support"
    return "implementation"


def build_candidate_role_audit(
    failure_rows: list[dict[str, Any]],
    *,
    focus_instance_ids: Iterable[str] = (),
) -> dict[str, Any]:
    focus = set(focus_instance_ids)
    total = Counter()
    per_task: list[dict[str, Any]] = []
    for row in failure_rows:
        candidates = []
        task_counts = Counter()
        for candidate in row.get("top_false_positive_score_decompositions", []):
            role = classify_candidate_role(candidate["file"])
            task_counts[role] += 1
            total[role] += 1
            candidates.append(
                {
                    "rank": candidate["rank"],
                    "file": candidate["file"],
                    "symbol": candidate["symbol"],
                    "chunk_type": candidate["chunk_type"],
                    "role": role,
                }
            )
        per_task.append(
            {
                "instance_id": row["instance_id"],
                "counts": _complete_role_counts(task_counts),
                "candidates": candidates,
                "focus_task": row["instance_id"] in focus,
            }
        )
    return {
        "phase": "7B",
        "classifier_scope": "diagnostic only; path-based; candidate universe and ranking unchanged",
        "rules": {
            "test": {
                "directory_segments": sorted(TEST_DIR_NAMES),
                "file_patterns": ["test_*.py", "*_test.py", "conftest.py"],
            },
            "other/support": {
                "directory_segments": sorted(SUPPORT_DIR_NAMES),
                "file_names": sorted(SUPPORT_FILE_NAMES),
            },
            "implementation": "all remaining candidate paths",
        },
        "top_false_positive_count": sum(total.values()),
        "counts": _complete_role_counts(total),
        "focus_instance_ids": sorted(focus),
        "per_task": per_task,
    }


def validate_taxonomy_records(records: list[dict[str, Any]]) -> None:
    seen: set[str] = set()
    for record in records:
        instance_id = record.get("instance_id")
        if not isinstance(instance_id, str) or not instance_id:
            raise ValueError("Taxonomy record requires a non-empty instance_id")
        if instance_id in seen:
            raise ValueError(f"Duplicate taxonomy instance_id: {instance_id}")
        seen.add(instance_id)
        labels = record.get("human_failure_labels")
        if not isinstance(labels, list) or any(label not in FAILURE_LABELS for label in labels):
            raise ValueError(f"Invalid failure labels for {instance_id}: {labels}")
        if record.get("confidence") not in CONFIDENCE_LEVELS:
            raise ValueError(f"Invalid confidence for {instance_id}: {record.get('confidence')}")
        evidence = record.get("evidence")
        if not isinstance(evidence, dict) or not evidence.get("observations"):
            raise ValueError(f"Taxonomy record requires evidence observations: {instance_id}")
        if not isinstance(record.get("notes"), str):
            raise ValueError(f"Taxonomy record requires notes: {instance_id}")


def _percentile(ordered: list[float], proportion: float) -> float:
    position = (len(ordered) - 1) * proportion
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def _complete_role_counts(counts: Counter[str]) -> dict[str, int]:
    return {
        "implementation": counts["implementation"],
        "test": counts["test"],
        "other/support": counts["other/support"],
    }


def _attribute_qualifier(node: ast.AST) -> str | None:
    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        return ".".join(reversed(parts))
    return None


def _clip_unit(value: float) -> float:
    return min(1.0, max(0.0, float(value)))
