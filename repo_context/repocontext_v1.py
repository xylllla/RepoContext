from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Protocol

from .dense import DENSE_DEFAULT_BATCH_SIZE, DENSE_DEFAULT_CACHE_DIR, DENSE_MODEL_ID, EmbeddingBackend
from .evaluation.phase7b import (
    ABLATION_VARIANTS,
    PHASE7C_K_SEED_VALUES,
    PHASE7C_LAMBDA_ROLE_VALUES,
    PHASE7C_LAMBDA_STRUCT_VALUES,
    STRUCTURAL_DENOMINATOR,
    STRUCTURAL_RELATIONS,
    classify_candidate_role,
    frozen_ablation_semantics,
)
from .hybrid import HybridRetriever, RRF_K, RRF_SOURCE_DEPTH
from .index import RepoIndex
from .retrievers import RetrievalResult, candidate_identity
from .structure_graph import CandidateIdentity, StructuralGraph, build_structure_graph

METHOD_ID = "repocontext_v1"
MAX_HYBRID_RRF_SCORE = 2.0 / (RRF_K + 1)
ROLE_SIGNALS = {"implementation": 1.0, "test": -1.0, "other/support": 0.0}


class StageOneRetriever(Protocol):
    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]: ...


@dataclass(frozen=True)
class RepoContextV1Parameters:
    k_seed: int
    lambda_struct: float
    lambda_role: float

    def __post_init__(self) -> None:
        if self.k_seed not in PHASE7C_K_SEED_VALUES:
            raise ValueError(f"K_seed is outside the frozen Phase 7C grid: {self.k_seed}")
        if self.lambda_struct not in PHASE7C_LAMBDA_STRUCT_VALUES:
            raise ValueError(
                f"lambda_struct is outside the frozen Phase 7C grid: {self.lambda_struct}"
            )
        if self.lambda_role not in PHASE7C_LAMBDA_ROLE_VALUES:
            raise ValueError(f"lambda_role is outside the frozen Phase 7C grid: {self.lambda_role}")

    def to_dict(self) -> dict[str, float | int]:
        return {
            "K_seed": self.k_seed,
            "lambda_struct": self.lambda_struct,
            "lambda_role": self.lambda_role,
        }


class RepoContextV1Retriever:
    """Frozen two-stage RepoContext-v1 implementation.

    Hyperparameters are intentionally required because Phase 7C.1 does not select a
    configuration from the preregistered grid.
    """

    def __init__(
        self,
        index: RepoIndex,
        *,
        parameters: RepoContextV1Parameters,
        variant: str = "V1",
        graph: StructuralGraph | None = None,
        stage_one: StageOneRetriever | None = None,
        dense_backend: EmbeddingBackend | None = None,
        candidate_fingerprint: str | None = None,
        dense_cache_dir: str | Path = DENSE_DEFAULT_CACHE_DIR,
        dense_batch_size: int = DENSE_DEFAULT_BATCH_SIZE,
        dense_device: str | None = None,
        dense_model_id: str = DENSE_MODEL_ID,
    ) -> None:
        if variant not in ABLATION_VARIANTS:
            raise ValueError(f"Unknown RepoContext-v1 variant: {variant}")
        self.index = index
        self.parameters = parameters
        self.variant = variant
        self.graph = graph or build_structure_graph(index)
        if len(self.graph.nodes) != len(index.chunks):
            raise ValueError("Structural graph candidate universe differs from RepoIndex")
        self.stage_one = stage_one or HybridRetriever(
            index,
            dense_backend=dense_backend,
            candidate_fingerprint=candidate_fingerprint,
            dense_cache_dir=dense_cache_dir,
            dense_batch_size=dense_batch_size,
            dense_device=dense_device,
            dense_model_id=dense_model_id,
            rrf_k=RRF_K,
            source_depth=RRF_SOURCE_DEPTH,
        )
        self.last_diagnostics: dict[str, Any] = {}

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        stage_one_results = self.stage_one.retrieve(query, top_k=len(self.index.chunks))
        return self.rerank_stage_one(stage_one_results, top_k=top_k)

    def rerank_stage_one(
        self,
        stage_one_results: list[RetrievalResult],
        *,
        top_k: int | None = 5,
    ) -> list[RetrievalResult]:
        _validate_stage_one(stage_one_results, self.graph)
        if self.variant == "B0":
            self.last_diagnostics = {
                "method_id": METHOD_ID,
                "variant": "B0",
                "b0_exact_hybrid_passthrough": True,
                "candidate_count": len(self.graph.nodes),
                "stage_one_union_count": len(stage_one_results),
            }
            return list(stage_one_results if top_k is None else stage_one_results[:top_k])

        semantics = frozen_ablation_semantics(self.variant, self.parameters.to_dict())
        disabled = set(semantics["disabled_relations"])
        stage_one_rank = {
            candidate_identity(result.chunk): rank
            for rank, result in enumerate(stage_one_results, start=1)
        }
        seed_norm = {
            identity: 0.0
            for identity in self.graph.nodes
        }
        for result in stage_one_results:
            identity = candidate_identity(result.chunk)
            seed_norm[identity] = normalize_hybrid_seed(result.score)

        seed_ids = [
            candidate_identity(result.chunk)
            for result in stage_one_results[: self.parameters.k_seed]
        ]
        relation_supports = propagate_relation_supports(
            self.graph,
            seed_norm,
            seed_ids,
            disabled_relations=disabled,
        )

        results: list[RetrievalResult] = []
        for identity, chunk in self.graph.nodes.items():
            components = {
                relation: relation_supports[relation][identity]
                for relation in STRUCTURAL_RELATIONS
            }
            structural_support = sum(components.values()) / STRUCTURAL_DENOMINATOR
            role = classify_candidate_role(chunk.file_path)
            role_signal = ROLE_SIGNALS[role]
            active = seed_norm[identity] > 0.0 or structural_support > 0.0
            role_contribution = (
                self.parameters.lambda_role * role_signal
                if active and semantics["role_enabled"]
                else 0.0
            )
            final_score = (
                seed_norm[identity]
                + self.parameters.lambda_struct * structural_support
                + role_contribution
            )
            results.append(
                RetrievalResult(
                    chunk=chunk,
                    score=final_score,
                    explanation={
                        "method_id": METHOD_ID,
                        "variant": self.variant,
                        "hybrid_rank": stage_one_rank.get(identity),
                        "seed_norm": seed_norm[identity],
                        "relation_support": components,
                        "structural_support": structural_support,
                        "structural_denominator": STRUCTURAL_DENOMINATOR,
                        "role": role,
                        "role_signal": role_signal,
                        "active": active,
                        "role_contribution": role_contribution,
                        "lambda_struct": self.parameters.lambda_struct,
                        "lambda_role": self.parameters.lambda_role,
                    },
                )
            )

        ordered = sorted(
            results,
            key=lambda result: (
                -result.score,
                stage_one_rank.get(candidate_identity(result.chunk), math.inf),
                candidate_identity(result.chunk),
            ),
        )
        self.last_diagnostics = {
            "method_id": METHOD_ID,
            "variant": self.variant,
            "parameters": self.parameters.to_dict(),
            "candidate_count": len(self.graph.nodes),
            "stage_one_union_count": len(stage_one_results),
            "propagating_seed_count": len(seed_ids),
            "disabled_relations": sorted(disabled),
            "structural_denominator": STRUCTURAL_DENOMINATOR,
        }
        return ordered if top_k is None else ordered[:top_k]

    def variant_config(self) -> dict[str, Any]:
        semantics = frozen_ablation_semantics(self.variant, self.parameters.to_dict())
        return {
            "method_id": METHOD_ID,
            "stage_one": {
                "method_id": "hybrid_rrf",
                "rrf_k": RRF_K,
                "source_depth": RRF_SOURCE_DEPTH,
            },
            "variant_semantics": semantics,
            "relations": list(STRUCTURAL_RELATIONS),
            "structural_denominator": STRUCTURAL_DENOMINATOR,
            "tie_break": [
                "final score descending",
                "frozen Hybrid rank ascending (missing infinity)",
                "candidate identity ascending",
            ],
        }


def normalize_hybrid_seed(score: float) -> float:
    return min(1.0, max(0.0, float(score) / MAX_HYBRID_RRF_SCORE))


def propagate_relation_supports(
    graph: StructuralGraph,
    seed_norm: dict[CandidateIdentity, float],
    seed_ids: Iterable[CandidateIdentity],
    *,
    disabled_relations: Iterable[str] = (),
) -> dict[str, dict[CandidateIdentity, float]]:
    disabled = set(disabled_relations)
    unknown = disabled - set(STRUCTURAL_RELATIONS)
    if unknown:
        raise ValueError(f"Unknown structural relations: {sorted(unknown)}")
    supports = {
        relation: {identity: 0.0 for identity in graph.nodes}
        for relation in STRUCTURAL_RELATIONS
    }
    for relation in STRUCTURAL_RELATIONS:
        if relation in disabled:
            continue
        for source in seed_ids:
            if source not in graph.nodes:
                continue
            degree = graph.out_degree(source, relation)
            if degree == 0:
                continue
            contribution = seed_norm.get(source, 0.0) / max(1, degree)
            for target in graph.targets(source, relation):
                supports[relation][target] += contribution
        for target in supports[relation]:
            supports[relation][target] = min(1.0, max(0.0, supports[relation][target]))
    return supports


def _validate_stage_one(
    stage_one_results: list[RetrievalResult],
    graph: StructuralGraph,
) -> None:
    identities = [candidate_identity(result.chunk) for result in stage_one_results]
    if len(identities) != len(set(identities)):
        raise ValueError("Frozen Hybrid Stage-1 ranking contains duplicate candidates")
    unknown = set(identities) - set(graph.nodes)
    if unknown:
        raise ValueError("Frozen Hybrid Stage-1 ranking is outside the RepoIndex candidate universe")
