from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from repo_context.dataset.schema import SCHEMA_VERSION
from repo_context.dense import (
    DENSE_DOCUMENT_REPRESENTATION,
    DENSE_DOCUMENT_REPRESENTATION_VERSION,
    DENSE_MODEL_ID,
    DENSE_NORMALIZE_EMBEDDINGS,
    DENSE_QUERY_PREFIX,
    DENSE_TRUST_REMOTE_CODE,
)
from repo_context.hybrid import HYBRID_DISPLAY_NAME, HYBRID_METHOD_FAMILY, HYBRID_METHOD_ID, RRF_K, RRF_SOURCE_DEPTH
from repo_context.retrievers import PathRetriever, StructureAwareRetriever
from repo_context.text import BM25_DEFAULT_B, BM25_DEFAULT_K1

BASELINE_SUITE_VERSION = "1"
DATASET_PIPELINE_VERSION = "0.1"
EVALUATION_PROTOCOL_VERSION = "0.1"
REQUIRED_METHODS = ("random", "path", "bm25", "dense_coderank", "hybrid_rrf", "structure")
CANDIDATE_IDENTITY_FIELDS = ["file_path", "symbol", "chunk_type", "start_line", "end_line"]
DENSE_MODEL_REVISION = "3c4b60807d71f79b43f3c4363786d9493691f8b1"
DENSE_MAX_SEQ_LENGTH = 8192
DENSE_EMBEDDING_DIMENSION = 768
EXECUTION_ONLY_KEYS = {
    "batch_size",
    "cache_hit",
    "cache_path",
    "cache_size_bytes",
    "candidate_encoding_seconds",
    "device",
    "query_encoding_seconds",
}
DENSE_ALGORITHM_KEYS = (
    "model_id",
    "model_revision",
    "query_source",
    "query_prefix",
    "document_representation",
    "document_representation_version",
    "max_seq_length",
    "similarity",
    "normalize_embeddings",
    "ann",
    "tie_break",
    "trust_remote_code",
    "embedding_dimension",
)


@dataclass(frozen=True)
class BaselineManifestValidationResult:
    ok: bool
    errors: list[str]
    warnings: list[str]


def validate_baseline_manifest(
    manifest_path: str | Path = "experiments/baselines_v1_manifest.json",
    *,
    repo_root: str | Path | None = None,
) -> BaselineManifestValidationResult:
    manifest_file = Path(manifest_path)
    root = Path(repo_root) if repo_root is not None else Path.cwd()
    errors: list[str] = []
    warnings: list[str] = []

    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return BaselineManifestValidationResult(False, [f"cannot load manifest: {exc}"], warnings)

    _validate_top_level(manifest, errors)
    _validate_methods(manifest, errors)
    _validate_candidate_contract(manifest, errors)
    _validate_artifacts(manifest, root, errors, warnings)
    return BaselineManifestValidationResult(not errors, errors, warnings)


def validate_or_raise(
    manifest_path: str | Path = "experiments/baselines_v1_manifest.json",
    *,
    repo_root: str | Path | None = None,
) -> None:
    result = validate_baseline_manifest(manifest_path, repo_root=repo_root)
    if not result.ok:
        raise ValueError("\n".join(result.errors))


def artifact_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_top_level(manifest: dict[str, Any], errors: list[str]) -> None:
    _expect(errors, "baseline_suite_version", manifest.get("baseline_suite_version"), BASELINE_SUITE_VERSION)
    _expect(errors, "dataset_pipeline_version", manifest.get("dataset_pipeline_version"), DATASET_PIPELINE_VERSION)
    _expect(errors, "dataset_schema_version", manifest.get("dataset_schema_version"), SCHEMA_VERSION)
    _expect(
        errors,
        "evaluation_protocol_version",
        manifest.get("evaluation_protocol_version"),
        EVALUATION_PROTOCOL_VERSION,
    )


def _validate_methods(manifest: dict[str, Any], errors: list[str]) -> None:
    methods = manifest.get("methods")
    if not isinstance(methods, dict):
        errors.append("methods must be an object")
        return

    for method in REQUIRED_METHODS:
        if method not in methods:
            errors.append(f"missing required method: {method}")
            continue
        _expect(errors, f"methods.{method}.method_id", methods[method].get("method_id"), method)

    _validate_random(methods.get("random", {}), errors)
    _validate_path(methods.get("path", {}), errors)
    _validate_bm25(methods.get("bm25", {}), errors)
    _validate_dense(methods.get("dense_coderank", {}), errors)
    _validate_hybrid(methods.get("hybrid_rrf", {}), errors)
    _validate_structure(methods.get("structure", {}), errors)


def _validate_random(method: dict[str, Any], errors: list[str]) -> None:
    config = _algorithm_config(method, "random", errors)
    _expect(errors, "methods.random.display_name", method.get("display_name"), "Random")
    _expect(errors, "methods.random.role", method.get("role"), "baseline")
    _expect(errors, "methods.random.algorithm_config.seed", config.get("seed"), 42)
    _expect(
        errors,
        "methods.random.algorithm_config.candidate_identity_fields",
        config.get("candidate_identity_fields"),
        CANDIDATE_IDENTITY_FIELDS,
    )


def _validate_path(method: dict[str, Any], errors: list[str]) -> None:
    config = _algorithm_config(method, "path", errors)
    _expect(errors, "methods.path.display_name", method.get("display_name"), "Path/Symbol Matching")
    _expect(errors, "methods.path.role", method.get("role"), "baseline")
    _expect(errors, "methods.path.algorithm_config.fields", config.get("fields"), ["file_path", "symbol"])
    _expect(errors, "methods.path.algorithm_config.tokenizer", config.get("tokenizer"), "repo_context.text.tokenize")
    _expect(errors, "methods.path.algorithm_config.weights.path", config.get("weights", {}).get("path"), PathRetriever.PATH_WEIGHT)
    _expect(
        errors,
        "methods.path.algorithm_config.weights.symbol",
        config.get("weights", {}).get("symbol"),
        PathRetriever.SYMBOL_WEIGHT,
    )


def _validate_bm25(method: dict[str, Any], errors: list[str]) -> None:
    config = _algorithm_config(method, "bm25", errors)
    _expect(errors, "methods.bm25.display_name", method.get("display_name"), "BM25")
    _expect(errors, "methods.bm25.role", method.get("role"), "baseline")
    _expect(errors, "methods.bm25.algorithm_config.indexed_fields", config.get("indexed_fields"), _bm25_fields())
    _expect(errors, "methods.bm25.algorithm_config.tokenizer", config.get("tokenizer"), "repo_context.text.tokenize")
    _expect(errors, "methods.bm25.algorithm_config.k1", config.get("k1"), BM25_DEFAULT_K1)
    _expect(errors, "methods.bm25.algorithm_config.b", config.get("b"), BM25_DEFAULT_B)


def _validate_dense(method: dict[str, Any], errors: list[str]) -> None:
    config = _algorithm_config(method, "dense_coderank", errors)
    _expect(errors, "methods.dense_coderank.display_name", method.get("display_name"), "Dense (CodeRankEmbed)")
    _expect(errors, "methods.dense_coderank.role", method.get("role"), "baseline")
    _forbid_execution_keys(errors, "methods.dense_coderank.algorithm_config", config)
    _expect(errors, "methods.dense_coderank.algorithm_config.model_id", config.get("model_id"), DENSE_MODEL_ID)
    _expect(
        errors,
        "methods.dense_coderank.algorithm_config.model_revision",
        config.get("model_revision"),
        DENSE_MODEL_REVISION,
    )
    _expect(
        errors,
        "methods.dense_coderank.algorithm_config.query_prefix",
        config.get("query_prefix"),
        DENSE_QUERY_PREFIX,
    )
    _expect(
        errors,
        "methods.dense_coderank.algorithm_config.document_representation",
        config.get("document_representation"),
        DENSE_DOCUMENT_REPRESENTATION,
    )
    _expect(
        errors,
        "methods.dense_coderank.algorithm_config.document_representation_version",
        config.get("document_representation_version"),
        DENSE_DOCUMENT_REPRESENTATION_VERSION,
    )
    _expect(errors, "methods.dense_coderank.algorithm_config.max_seq_length", config.get("max_seq_length"), DENSE_MAX_SEQ_LENGTH)
    _expect(
        errors,
        "methods.dense_coderank.algorithm_config.normalize_embeddings",
        config.get("normalize_embeddings"),
        DENSE_NORMALIZE_EMBEDDINGS,
    )
    _expect(
        errors,
        "methods.dense_coderank.algorithm_config.trust_remote_code",
        config.get("trust_remote_code"),
        DENSE_TRUST_REMOTE_CODE,
    )


def _validate_hybrid(method: dict[str, Any], errors: list[str]) -> None:
    config = _algorithm_config(method, "hybrid_rrf", errors)
    _expect(errors, "methods.hybrid_rrf.display_name", method.get("display_name"), HYBRID_DISPLAY_NAME)
    _expect(errors, "methods.hybrid_rrf.role", method.get("role"), "baseline")
    _expect(errors, "methods.hybrid_rrf.family", method.get("family"), HYBRID_METHOD_FAMILY)
    _forbid_execution_keys(errors, "methods.hybrid_rrf.algorithm_config", config)
    _expect(errors, "methods.hybrid_rrf.algorithm_config.components", config.get("components"), ["bm25", "dense_coderank"])
    _expect(errors, "methods.hybrid_rrf.algorithm_config.rrf_k", config.get("rrf_k"), RRF_K)
    _expect(errors, "methods.hybrid_rrf.algorithm_config.source_depth", config.get("source_depth"), RRF_SOURCE_DEPTH)
    _expect(errors, "methods.hybrid_rrf.algorithm_config.rank_indexing", config.get("rank_indexing"), "1-based")


def _validate_structure(method: dict[str, Any], errors: list[str]) -> None:
    config = _algorithm_config(method, "structure", errors)
    _expect(errors, "methods.structure.display_name", method.get("display_name"), "RepoContext-v0")
    _expect(errors, "methods.structure.role", method.get("role"), "project_method_v0")
    _expect(errors, "methods.structure.family", method.get("family"), "structure-aware")
    weights = config.get("weights", {})
    _expect(errors, "methods.structure.algorithm_config.weights.path", weights.get("path"), StructureAwareRetriever.PATH_WEIGHT)
    _expect(
        errors,
        "methods.structure.algorithm_config.weights.symbol",
        weights.get("symbol"),
        StructureAwareRetriever.SYMBOL_WEIGHT,
    )
    _expect(errors, "methods.structure.algorithm_config.weights.call", weights.get("call"), StructureAwareRetriever.CALL_WEIGHT)
    _expect(errors, "methods.structure.algorithm_config.weights.import", weights.get("import"), StructureAwareRetriever.IMPORT_WEIGHT)
    _expect(
        errors,
        "methods.structure.algorithm_config.compact_bonus",
        config.get("compact_bonus"),
        StructureAwareRetriever.COMPACT_BONUS,
    )
    _expect(
        errors,
        "methods.structure.algorithm_config.compact_max_lines",
        config.get("compact_max_lines"),
        StructureAwareRetriever.COMPACT_MAX_LINES,
    )
    _expect(errors, "methods.structure.algorithm_config.type_prior", config.get("type_prior"), StructureAwareRetriever.TYPE_PRIOR)


def _validate_candidate_contract(manifest: dict[str, Any], errors: list[str]) -> None:
    contract = manifest.get("candidate_contract", {})
    _expect(errors, "candidate_contract.candidate_unit", contract.get("candidate_unit"), "CodeChunk")
    _expect(errors, "candidate_contract.candidate_identity_fields", contract.get("candidate_identity_fields"), CANDIDATE_IDENTITY_FIELDS)
    _expect(
        errors,
        "candidate_contract.candidate_fingerprint_function",
        contract.get("candidate_fingerprint_function"),
        "repo_context.evaluation.metrics.candidate_fingerprint",
    )


def _validate_artifacts(
    manifest: dict[str, Any],
    repo_root: Path,
    errors: list[str],
    warnings: list[str],
) -> None:
    artifacts = manifest.get("artifacts", {})
    methods = manifest.get("methods", {})
    if not isinstance(artifacts, dict):
        errors.append("artifacts must be an object")
        return

    for artifact_id, artifact in artifacts.items():
        path_text = artifact.get("artifact_path")
        if not path_text:
            errors.append(f"artifacts.{artifact_id}.artifact_path is required")
            continue
        path = _resolve_artifact_path(path_text, repo_root)
        if artifact.get("status") not in {None, "available_tracked", "available_untracked"}:
            warnings.append(f"artifacts.{artifact_id} has non-local status: {artifact.get('status')}")
            continue
        if not path.exists():
            errors.append(f"artifacts.{artifact_id} missing: {path}")
            continue
        expected_sha = artifact.get("sha256")
        actual_sha = artifact_sha256(path)
        _expect(errors, f"artifacts.{artifact_id}.sha256", actual_sha, expected_sha)
        if artifact_id in methods:
            try:
                result = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                errors.append(f"artifacts.{artifact_id} cannot be parsed as JSON: {exc}")
                continue
            _validate_artifact_method_config(artifact_id, result, methods, manifest, errors)
        elif artifact_id == "comparison":
            _validate_comparison_artifact(path, errors)


def _validate_artifact_method_config(
    method_id: str,
    result: dict[str, Any],
    methods: dict[str, Any],
    manifest: dict[str, Any],
    errors: list[str],
) -> None:
    method = methods[method_id]
    config = result.get("method_config", {})
    expected = method.get("algorithm_config", {})
    _expect(errors, f"artifacts.{method_id}.method_id", result.get("method_id"), method["method_id"])
    _expect(errors, f"artifacts.{method_id}.display_name", result.get("display_name"), method["display_name"])
    _expect(
        errors,
        f"artifacts.{method_id}.evaluation_protocol_version",
        result.get("evaluation_protocol_version"),
        manifest.get("evaluation_protocol_version"),
    )
    if method_id == "random":
        _expect(errors, "artifacts.random.method_config.seed", config.get("seed"), expected.get("seed"))
        _expect(
            errors,
            "artifacts.random.method_config.deterministic_algorithm",
            config.get("deterministic_algorithm"),
            expected.get("deterministic_algorithm"),
        )
        _expect(errors, "artifacts.random.method_config.tie_break", config.get("tie_break"), expected.get("tie_break"))
    elif method_id == "path":
        _expect(errors, "artifacts.path.method_config.fields", config.get("fields"), expected.get("fields"))
        _expect(errors, "artifacts.path.method_config.tokenization", config.get("tokenization"), expected.get("tokenizer"))
        _expect(errors, "artifacts.path.method_config.scoring_rule", config.get("scoring_rule"), expected.get("scoring_rule"))
        _expect(errors, "artifacts.path.method_config.tie_break", config.get("tie_break"), expected.get("tie_break"))
    elif method_id == "bm25":
        _validate_bm25_artifact_config(config, expected, "artifacts.bm25.method_config", errors)
    elif method_id == "dense_coderank":
        _validate_dense_artifact_config(config, expected, "artifacts.dense_coderank.method_config", errors)
    elif method_id == HYBRID_METHOD_ID:
        _validate_hybrid_artifact_config(config, methods, errors)
    elif method_id == "structure":
        _expect(errors, "artifacts.structure.method_config.indexed_fields", config.get("indexed_fields"), expected.get("indexed_fields"))
        _expect(errors, "artifacts.structure.method_config.score_formula", config.get("score_formula"), expected.get("score_formula"))
        _expect(errors, "artifacts.structure.method_config.signals", config.get("signals"), expected.get("signals"))
        _expect(errors, "artifacts.structure.method_config.tokenization", config.get("tokenization"), expected.get("tokenizer"))
        _expect(errors, "artifacts.structure.method_config.tie_break", config.get("tie_break"), expected.get("tie_break"))


def _validate_bm25_artifact_config(
    config: dict[str, Any], expected: dict[str, Any], path: str, errors: list[str]
) -> None:
    for key in (
        "indexed_fields",
        "k1",
        "b",
        "idf_variant",
        "score_formula",
        "tie_break",
        "document_length",
        "representation_note",
    ):
        _expect(errors, f"{path}.{key}", config.get(key), expected.get(key))
    _expect(errors, f"{path}.tokenization", config.get("tokenization"), expected.get("tokenizer"))


def _validate_dense_artifact_config(
    config: dict[str, Any], expected: dict[str, Any], path: str, errors: list[str]
) -> None:
    for key in DENSE_ALGORITHM_KEYS:
        _expect(errors, f"{path}.{key}", config.get(key), expected.get(key))


def _validate_hybrid_artifact_config(
    config: dict[str, Any],
    methods: dict[str, Any],
    errors: list[str],
) -> None:
    for required in (HYBRID_METHOD_ID, "bm25", "dense_coderank"):
        if required not in methods:
            errors.append(f"artifacts.hybrid_rrf cannot validate component config because {required} is missing")
            return
    expected = methods[HYBRID_METHOD_ID]["algorithm_config"]
    for key in (
        "components",
        "rrf_k",
        "source_depth",
        "rank_indexing",
        "fusion",
        "tie_break",
        "dense_model_id",
        "dense_model_revision",
        "dense_document_representation_version",
    ):
        _expect(errors, f"artifacts.hybrid_rrf.method_config.{key}", config.get(key), expected.get(key))
    _validate_bm25_artifact_config(
        config.get("bm25_config", {}),
        methods["bm25"]["algorithm_config"],
        "artifacts.hybrid_rrf.method_config.bm25_config",
        errors,
    )
    _validate_dense_artifact_config(
        config.get("dense_config", {}),
        methods["dense_coderank"]["algorithm_config"],
        "artifacts.hybrid_rrf.method_config.dense_config",
        errors,
    )


def _validate_comparison_artifact(path: Path, errors: list[str]) -> None:
    try:
        comparison = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"artifacts.comparison cannot be parsed as JSON: {exc}")
        return
    methods = comparison.get("methods", {})
    for method in REQUIRED_METHODS:
        if method not in methods:
            errors.append(f"artifacts.comparison missing method: {method}")


def _algorithm_config(method: dict[str, Any], method_id: str, errors: list[str]) -> dict[str, Any]:
    config = method.get("algorithm_config")
    if not isinstance(config, dict):
        errors.append(f"methods.{method_id}.algorithm_config must be an object")
        return {}
    return config


def _forbid_execution_keys(errors: list[str], path: str, config: dict[str, Any]) -> None:
    present = sorted(EXECUTION_ONLY_KEYS & set(config))
    if present:
        errors.append(f"{path} contains execution-only keys: {present}")


def _resolve_artifact_path(path_text: str, repo_root: Path) -> Path:
    path = Path(path_text)
    return path if path.is_absolute() else repo_root / path


def _bm25_fields() -> list[str]:
    return ["file_path", "chunk_type", "symbol", "text"]


def _expect(errors: list[str], path: str, actual: Any, expected: Any) -> None:
    if actual != expected:
        errors.append(f"{path} mismatch: actual={actual!r} expected={expected!r}")
