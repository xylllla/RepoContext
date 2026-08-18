from __future__ import annotations

import builtins
import copy
import json
from pathlib import Path

from repo_context.dense import (
    DENSE_DOCUMENT_REPRESENTATION,
    DENSE_DOCUMENT_REPRESENTATION_VERSION,
    DENSE_MODEL_ID,
    DENSE_QUERY_PREFIX,
)
from repo_context.evaluation.baseline_manifest import (
    CANDIDATE_IDENTITY_FIELDS,
    DENSE_MODEL_REVISION,
    REQUIRED_METHODS,
    artifact_sha256,
    validate_baseline_manifest,
)
from repo_context.hybrid import RRF_K, RRF_SOURCE_DEPTH
from repo_context.retrievers import PathRetriever, StructureAwareRetriever
from repo_context.text import BM25_DEFAULT_B, BM25_DEFAULT_K1

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "experiments" / "baselines_v1_manifest.json"


def test_manifest_contains_all_required_methods():
    manifest = _load_manifest()

    assert set(REQUIRED_METHODS) <= set(manifest["methods"])
    assert manifest["candidate_contract"]["candidate_identity_fields"] == CANDIDATE_IDENTITY_FIELDS
    assert validate_baseline_manifest(MANIFEST, repo_root=ROOT).ok


def test_bm25_runtime_constants_and_artifact_config_match_manifest():
    config = _load_manifest()["methods"]["bm25"]["algorithm_config"]

    assert config["k1"] == BM25_DEFAULT_K1
    assert config["b"] == BM25_DEFAULT_B
    assert config["indexed_fields"] == ["file_path", "chunk_type", "symbol", "text"]
    assert config["tokenizer"] == "repo_context.text.tokenize"


def test_dense_algorithm_identity_matches_manifest():
    config = _load_manifest()["methods"]["dense_coderank"]["algorithm_config"]

    assert config["model_id"] == DENSE_MODEL_ID
    assert config["model_revision"] == DENSE_MODEL_REVISION
    assert config["query_prefix"] == DENSE_QUERY_PREFIX
    assert config["document_representation"] == DENSE_DOCUMENT_REPRESENTATION
    assert config["document_representation_version"] == DENSE_DOCUMENT_REPRESENTATION_VERSION
    assert "device" not in config
    assert "batch_size" not in config


def test_hybrid_rrf_constants_match_manifest():
    config = _load_manifest()["methods"]["hybrid_rrf"]["algorithm_config"]

    assert config["components"] == ["bm25", "dense_coderank"]
    assert config["rrf_k"] == RRF_K
    assert config["source_depth"] == RRF_SOURCE_DEPTH
    assert config["rank_indexing"] == "1-based"


def test_repocontext_v0_weights_match_manifest():
    config = _load_manifest()["methods"]["structure"]["algorithm_config"]
    weights = config["weights"]

    assert _load_manifest()["methods"]["structure"]["role"] == "project_method_v0"
    assert weights["path"] == StructureAwareRetriever.PATH_WEIGHT
    assert weights["symbol"] == StructureAwareRetriever.SYMBOL_WEIGHT
    assert weights["call"] == StructureAwareRetriever.CALL_WEIGHT
    assert weights["import"] == StructureAwareRetriever.IMPORT_WEIGHT
    assert config["compact_bonus"] == StructureAwareRetriever.COMPACT_BONUS
    assert config["compact_max_lines"] == StructureAwareRetriever.COMPACT_MAX_LINES
    assert config["type_prior"] == StructureAwareRetriever.TYPE_PRIOR


def test_dense_execution_only_device_and_batch_do_not_define_identity(tmp_path: Path):
    manifest = _load_manifest()
    artifact = _load_artifact("dense_coderank")
    artifact["method_config"]["device"] = "different-runtime-device"
    artifact["method_config"]["batch_size"] = 999
    artifact_path = _write_json(tmp_path / "dense_runtime_changed.json", artifact)
    manifest["artifacts"]["dense_coderank"]["artifact_path"] = str(artifact_path)
    manifest["artifacts"]["dense_coderank"]["sha256"] = artifact_sha256(artifact_path)

    result = validate_baseline_manifest(_write_manifest(tmp_path, manifest), repo_root=ROOT)

    assert result.ok, result.errors


def test_dense_algorithm_revision_mismatch_fails_validation(tmp_path: Path):
    manifest = _load_manifest()
    artifact = _load_artifact("dense_coderank")
    artifact["method_config"]["model_revision"] = "wrong-revision"
    artifact_path = _write_json(tmp_path / "dense_revision_changed.json", artifact)
    manifest["artifacts"]["dense_coderank"]["artifact_path"] = str(artifact_path)
    manifest["artifacts"]["dense_coderank"]["sha256"] = artifact_sha256(artifact_path)

    result = validate_baseline_manifest(_write_manifest(tmp_path, manifest), repo_root=ROOT)

    assert not result.ok
    assert any("model_revision" in error for error in result.errors)


def test_artifact_sha_mismatch_fails_validation(tmp_path: Path):
    manifest = _load_manifest()
    manifest["artifacts"]["random"]["sha256"] = "0" * 64

    result = validate_baseline_manifest(_write_manifest(tmp_path, manifest), repo_root=ROOT)

    assert not result.ok
    assert any("artifacts.random.sha256" in error for error in result.errors)


def test_missing_required_method_fails_validation(tmp_path: Path):
    manifest = _load_manifest()
    del manifest["methods"]["bm25"]

    result = validate_baseline_manifest(_write_manifest(tmp_path, manifest), repo_root=ROOT)

    assert not result.ok
    assert any("missing required method: bm25" in error for error in result.errors)


def test_validator_does_not_require_model_download_or_gpu(monkeypatch):
    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name.split(".")[0] in {"sentence_transformers", "torch"}:
            raise AssertionError(f"validator should not import {name}")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)

    result = validate_baseline_manifest(MANIFEST, repo_root=ROOT)

    assert result.ok, result.errors


def _load_manifest() -> dict:
    return copy.deepcopy(json.loads(MANIFEST.read_text(encoding="utf-8")))


def _load_artifact(method: str) -> dict:
    manifest = _load_manifest()
    path = ROOT / manifest["artifacts"][method]["artifact_path"]
    return json.loads(path.read_text(encoding="utf-8"))


def _write_manifest(tmp_path: Path, manifest: dict) -> Path:
    return _write_json(tmp_path / "manifest.json", manifest)


def _write_json(path: Path, item: dict) -> Path:
    path.write_text(json.dumps(item, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
