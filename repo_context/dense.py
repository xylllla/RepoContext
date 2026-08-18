from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from .index import RepoIndex
from .retrievers import RetrievalResult, candidate_identity
from .schema import CodeChunk

DENSE_MODEL_ID = "nomic-ai/CodeRankEmbed"
DENSE_QUERY_PREFIX = "Represent this query for searching relevant code: "
DENSE_METHOD_ID = "dense_coderank"
DENSE_DISPLAY_NAME = "Dense (CodeRankEmbed)"
DENSE_METHOD_FAMILY = "dense-code"
DENSE_DOCUMENT_REPRESENTATION = "CodeChunk.text"
DENSE_DOCUMENT_REPRESENTATION_VERSION = "dense-code-v1"
DENSE_DEFAULT_BATCH_SIZE = 32
DENSE_DEFAULT_CACHE_DIR = Path("data/cache/embeddings")
DENSE_NORMALIZE_EMBEDDINGS = True
DENSE_TRUST_REMOTE_CODE = True


class DenseDependencyError(RuntimeError):
    pass


class DenseCacheMissError(RuntimeError):
    pass


class EmbeddingBackend(Protocol):
    model_id: str
    model_revision: str | None
    max_seq_length: int
    device: str
    embedding_dimension: int | None

    def encode_documents(self, texts: list[str], batch_size: int) -> np.ndarray: ...

    def encode_query(self, texts: list[str], batch_size: int) -> np.ndarray: ...

    def count_tokens(self, text: str) -> int: ...


@dataclass(frozen=True)
class DenseCachePaths:
    path: Path
    embeddings_path: Path
    metadata_path: Path


class SentenceTransformerEmbeddingBackend:
    def __init__(
        self,
        model_id: str = DENSE_MODEL_ID,
        device: str | None = None,
        trust_remote_code: bool = DENSE_TRUST_REMOTE_CODE,
    ):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise DenseDependencyError(
                "Dense retrieval requires sentence-transformers, transformers, and torch. "
                "Install the minimal dense dependencies before running CodeRankEmbed."
            ) from exc

        kwargs: dict[str, Any] = {"trust_remote_code": trust_remote_code}
        if device:
            kwargs["device"] = device
        self.model = SentenceTransformer(model_id, **kwargs)
        if hasattr(self.model, "eval"):
            self.model.eval()

        self.model_id = model_id
        self.model_revision = _resolve_model_revision(self.model)
        self.max_seq_length = _resolve_max_seq_length(self.model)
        _configure_sentence_transformer_max_length(self.model, self.max_seq_length)
        self.device = str(getattr(self.model, "device", device or "auto"))
        self.embedding_dimension = _resolve_embedding_dimension(self.model)
        self._tokenizer = _resolve_tokenizer(self.model)

    def encode_documents(self, texts: list[str], batch_size: int) -> np.ndarray:
        return self._encode(texts, batch_size=batch_size)

    def encode_query(self, texts: list[str], batch_size: int) -> np.ndarray:
        return self._encode(texts, batch_size=batch_size)

    def count_tokens(self, text: str) -> int:
        if self._tokenizer is None:
            return len(text.split())
        encoded = self._tokenizer(text, add_special_tokens=True, truncation=False)
        input_ids = encoded.get("input_ids", [])
        return len(input_ids)

    def _encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        try:
            import torch
        except ImportError:
            torch = None

        if torch is None:
            embeddings = self.model.encode(
                texts,
                batch_size=batch_size,
                convert_to_numpy=True,
                normalize_embeddings=False,
                show_progress_bar=False,
            )
        else:
            with torch.no_grad():
                embeddings = self.model.encode(
                    texts,
                    batch_size=batch_size,
                    convert_to_numpy=True,
                    normalize_embeddings=False,
                    show_progress_bar=False,
                )
        return np.asarray(embeddings, dtype=np.float32)


class DenseEmbeddingCache:
    def __init__(self, root: str | Path = DENSE_DEFAULT_CACHE_DIR):
        self.root = Path(root)

    def paths_for(self, metadata: dict[str, Any]) -> DenseCachePaths:
        key = dense_cache_key(metadata)
        path = self.root / key
        return DenseCachePaths(
            path=path,
            embeddings_path=path / "embeddings.npy",
            metadata_path=path / "metadata.json",
        )

    def load(self, metadata: dict[str, Any]) -> np.ndarray | None:
        paths = self.paths_for(metadata)
        if not paths.embeddings_path.exists() or not paths.metadata_path.exists():
            return None
        try:
            cached_metadata = json.loads(paths.metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if cached_metadata != metadata:
            return None
        try:
            embeddings = np.load(paths.embeddings_path)
        except OSError:
            return None
        if embeddings.shape[0] != metadata["candidate_count"]:
            return None
        return np.asarray(embeddings, dtype=np.float32)

    def save(self, metadata: dict[str, Any], embeddings: np.ndarray) -> DenseCachePaths:
        paths = self.paths_for(metadata)
        paths.path.mkdir(parents=True, exist_ok=True)
        np.save(paths.embeddings_path, np.asarray(embeddings, dtype=np.float32))
        paths.metadata_path.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return paths


class DenseRetriever:
    def __init__(
        self,
        index: RepoIndex,
        backend: EmbeddingBackend | None = None,
        *,
        candidate_fingerprint: str | None = None,
        cache_dir: str | Path = DENSE_DEFAULT_CACHE_DIR,
        batch_size: int = DENSE_DEFAULT_BATCH_SIZE,
        model_id: str = DENSE_MODEL_ID,
        device: str | None = None,
        normalize_embeddings: bool = DENSE_NORMALIZE_EMBEDDINGS,
        allow_cache_miss: bool = True,
    ):
        self.index = index
        self.backend = backend or SentenceTransformerEmbeddingBackend(model_id=model_id, device=device)
        self.batch_size = batch_size
        self.normalize_embeddings = normalize_embeddings
        self.allow_cache_miss = allow_cache_miss
        self.ordered_chunks = sorted(index.chunks, key=candidate_identity)
        self.candidate_fingerprint = candidate_fingerprint or _fingerprint_ordered_candidates(self.ordered_chunks)
        self.documents = [chunk.text for chunk in self.ordered_chunks]
        self.candidate_token_counts = [self.backend.count_tokens(text) for text in self.documents]
        self.cache = DenseEmbeddingCache(cache_dir)
        self.last_diagnostics: dict[str, Any] = {}

        self.cache_metadata = self._cache_metadata()
        self.cache_paths = self.cache.paths_for(self.cache_metadata)
        self.embeddings, self.cache_hit, self.candidate_encoding_seconds = self._load_or_encode_candidates()
        self.embedding_dimension = int(self.embeddings.shape[1]) if self.embeddings.ndim == 2 else None

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        dense_query = dense_query_text(query)
        start = time.perf_counter()
        query_embedding = self.backend.encode_query([dense_query], batch_size=1)
        query_embedding = _normalize_rows(np.asarray(query_embedding, dtype=np.float32))
        query_encoding_seconds = time.perf_counter() - start

        if query_embedding.shape[0] != 1:
            raise ValueError("Dense query encoder must return exactly one embedding for one query.")
        scores = self.embeddings @ query_embedding[0]
        results = [
            RetrievalResult(
                chunk,
                float(scores[idx]),
                {"method": DENSE_METHOD_ID, "similarity": "cosine"},
            )
            for idx, chunk in enumerate(self.ordered_chunks)
        ]
        self.last_diagnostics = self._diagnostics(dense_query, query_encoding_seconds)
        return sorted(results, key=lambda result: (-result.score, candidate_identity(result.chunk)))[:top_k]

    def method_config(self) -> dict[str, Any]:
        config = dense_method_config(self.backend, batch_size=self.batch_size, normalize_embeddings=self.normalize_embeddings)
        if config["embedding_dimension"] is None:
            config["embedding_dimension"] = self.embedding_dimension
        return config

    def _load_or_encode_candidates(self) -> tuple[np.ndarray, bool, float]:
        cached = self.cache.load(self.cache_metadata)
        if cached is not None:
            return cached, True, 0.0
        if not self.allow_cache_miss:
            raise DenseCacheMissError(
                f"Dense embedding cache missing or invalid for candidate fingerprint "
                f"{self.candidate_fingerprint}: {self.cache_paths.path}"
            )

        start = time.perf_counter()
        embeddings = self.backend.encode_documents(self.documents, batch_size=self.batch_size)
        embeddings = np.asarray(embeddings, dtype=np.float32)
        if embeddings.shape[0] != len(self.ordered_chunks):
            raise ValueError("Dense document encoder returned a row count that does not match candidates.")
        if self.normalize_embeddings:
            embeddings = _normalize_rows(embeddings)
        elapsed = time.perf_counter() - start
        self.cache_paths = self.cache.save(self.cache_metadata, embeddings)
        return embeddings, False, elapsed

    def _cache_metadata(self) -> dict[str, Any]:
        identities = [_identity_as_list(chunk) for chunk in self.ordered_chunks]
        return {
            "model_id": self.backend.model_id,
            "model_revision": self.backend.model_revision,
            "candidate_fingerprint": self.candidate_fingerprint,
            "candidate_count": len(self.ordered_chunks),
            "candidate_identities": identities,
            "document_fingerprint": _document_fingerprint(self.documents),
            "document_representation": DENSE_DOCUMENT_REPRESENTATION,
            "document_representation_version": DENSE_DOCUMENT_REPRESENTATION_VERSION,
            "max_seq_length": self.backend.max_seq_length,
            "normalize_embeddings": self.normalize_embeddings,
        }

    def _diagnostics(self, dense_query: str, query_encoding_seconds: float) -> dict[str, Any]:
        max_len = self.backend.max_seq_length
        truncated_candidate_count = sum(1 for count in self.candidate_token_counts if count > max_len)
        query_token_count = self.backend.count_tokens(dense_query)
        return {
            "candidate_count": len(self.ordered_chunks),
            "truncated_candidate_count": truncated_candidate_count,
            "truncated_candidate_ratio": truncated_candidate_count / max(1, len(self.ordered_chunks)),
            "max_candidate_token_count_observed": max(self.candidate_token_counts, default=0),
            "query_token_count": query_token_count,
            "query_truncated": query_token_count > max_len,
            "max_seq_length": max_len,
            "batch_size": self.batch_size,
            "device": self.backend.device,
            "cache_hit": self.cache_hit,
            "cache_path": str(self.cache_paths.path),
            "cache_size_bytes": _directory_size(self.cache_paths.path),
            "candidate_encoding_seconds": self.candidate_encoding_seconds,
            "query_encoding_seconds": query_encoding_seconds,
        }


def is_dense_method(method: str) -> bool:
    return method.lower() in {"dense", DENSE_METHOD_ID}


def dense_query_text(query: str) -> str:
    return DENSE_QUERY_PREFIX + query


def dense_method_config(
    backend: EmbeddingBackend | None = None,
    *,
    batch_size: int = DENSE_DEFAULT_BATCH_SIZE,
    normalize_embeddings: bool = DENSE_NORMALIZE_EMBEDDINGS,
    requested_device: str | None = None,
    model_id: str = DENSE_MODEL_ID,
) -> dict[str, Any]:
    return {
        "method_id": DENSE_METHOD_ID,
        "display_name": DENSE_DISPLAY_NAME,
        "family": DENSE_METHOD_FAMILY,
        "model_id": backend.model_id if backend is not None else model_id,
        "model_revision": backend.model_revision if backend is not None else None,
        "trust_remote_code": DENSE_TRUST_REMOTE_CODE,
        "query_source": "DatasetInstance.query",
        "query_prefix": DENSE_QUERY_PREFIX,
        "document_representation": DENSE_DOCUMENT_REPRESENTATION,
        "document_representation_version": DENSE_DOCUMENT_REPRESENTATION_VERSION,
        "similarity": "cosine",
        "normalize_embeddings": normalize_embeddings,
        "max_seq_length": backend.max_seq_length if backend is not None else None,
        "batch_size": batch_size,
        "device": backend.device if backend is not None else requested_device,
        "embedding_dimension": backend.embedding_dimension if backend is not None else None,
        "tie_break": "score descending, then candidate identity ascending",
        "ann": "none; exact cosine ranking over all candidates",
    }


def dense_cache_key(metadata: dict[str, Any]) -> str:
    key_payload = {
        "model_id": metadata["model_id"],
        "model_revision": metadata.get("model_revision"),
        "candidate_fingerprint": metadata["candidate_fingerprint"],
        "document_fingerprint": metadata["document_fingerprint"],
        "document_representation_version": metadata["document_representation_version"],
        "max_seq_length": metadata["max_seq_length"],
        "normalize_embeddings": metadata["normalize_embeddings"],
    }
    payload = json.dumps(key_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize_rows(values: np.ndarray) -> np.ndarray:
    if values.ndim == 1:
        values = values.reshape(1, -1)
    norms = np.linalg.norm(values, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    return values / norms


def _fingerprint_ordered_candidates(chunks: list[CodeChunk]) -> str:
    identities = [_identity_as_list(chunk) for chunk in chunks]
    payload = json.dumps(identities, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _identity_as_list(chunk: CodeChunk) -> list[Any]:
    return list(candidate_identity(chunk))


def _document_fingerprint(documents: list[str]) -> str:
    payload = json.dumps(documents, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _directory_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(item.stat().st_size for item in path.glob("*") if item.is_file())


def _resolve_tokenizer(model: Any) -> Any | None:
    tokenizer = getattr(model, "tokenizer", None)
    if tokenizer is not None:
        return tokenizer
    try:
        first_module = model[0]
    except Exception:
        return None
    return getattr(first_module, "tokenizer", None)


def _resolve_model_revision(model: Any) -> str | None:
    for attr in ("model_revision", "revision"):
        value = getattr(model, attr, None)
        if value:
            return str(value)
    for module in _iter_model_modules(model):
        config = getattr(getattr(module, "auto_model", None), "config", None)
        commit_hash = getattr(config, "_commit_hash", None)
        if commit_hash:
            return str(commit_hash)
    return None


def _resolve_max_seq_length(model: Any) -> int:
    value = getattr(model, "max_seq_length", None)
    if isinstance(value, int) and value > 0:
        return value
    tokenizer = _resolve_tokenizer(model)
    tokenizer_length = getattr(tokenizer, "model_max_length", None)
    if isinstance(tokenizer_length, int) and 0 < tokenizer_length < 1_000_000:
        return tokenizer_length
    return 8192


def _resolve_embedding_dimension(model: Any) -> int | None:
    getter = getattr(model, "get_sentence_embedding_dimension", None)
    if callable(getter):
        value = getter()
        if value is not None:
            return int(value)
    return None


def _configure_sentence_transformer_max_length(model: Any, max_seq_length: int) -> None:
    try:
        setattr(model, "max_seq_length", max_seq_length)
    except Exception:
        pass
    for module in _iter_model_modules(model):
        for attr in ("max_seq_length", "max_length"):
            if hasattr(module, attr):
                try:
                    setattr(module, attr, max_seq_length)
                except Exception:
                    pass
        processing_kwargs = getattr(module, "processing_kwargs", None)
        if isinstance(processing_kwargs, dict):
            text_kwargs = processing_kwargs.setdefault("text", {})
            if isinstance(text_kwargs, dict):
                text_kwargs["max_length"] = max_seq_length
                text_kwargs["truncation"] = "longest_first"
        tokenizer = getattr(module, "tokenizer", None) or getattr(module, "processor", None)
        if tokenizer is not None and hasattr(tokenizer, "model_max_length"):
            try:
                setattr(tokenizer, "model_max_length", max_seq_length)
            except Exception:
                pass


def _iter_model_modules(model: Any) -> list[Any]:
    modules = getattr(model, "_modules", None)
    if isinstance(modules, dict):
        return list(modules.values())
    try:
        return list(model)
    except Exception:
        return []
