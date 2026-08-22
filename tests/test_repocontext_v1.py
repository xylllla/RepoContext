from __future__ import annotations

from pathlib import Path

import pytest

from repo_context.evaluation.phase7c1 import load_phase7c1_dev30
from repo_context.hybrid import reciprocal_rank_fusion
from repo_context.index import RepoIndex
from repo_context.repocontext_v1 import (
    MAX_HYBRID_RRF_SCORE,
    RepoContextV1Parameters,
    RepoContextV1Retriever,
    propagate_relation_supports,
)
from repo_context.retrievers import RetrievalResult, candidate_identity
from repo_context.structure_graph import (
    CALL_RESOLUTION_REASONS,
    build_structure_graph,
)


PARAMETERS = RepoContextV1Parameters(k_seed=10, lambda_struct=0.25, lambda_role=0.2)


def test_true_call_extraction_excludes_arbitrary_name_and_attribute(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": """
def caller():
    target
    obj.target
    target()

def target():
    pass
""",
        },
    )

    caller = _identity(graph, "src/a.py", "caller")
    records = [item for item in graph.call_resolutions if item.caller == caller]

    assert [(item.call.basename, item.reason) for item in records] == [("target", "same_file")]


def test_class_candidate_does_not_inherit_calls_from_method_body(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": """
class Owner:
    def run(self):
        target()

def target():
    pass
""",
        },
    )

    owner = _identity(graph, "src/a.py", "Owner")
    method = _identity(graph, "src/a.py", "Owner.run")

    assert not [item for item in graph.call_resolutions if item.caller == owner]
    assert [item.call.basename for item in graph.call_resolutions if item.caller == method] == ["target"]


def test_function_candidate_excludes_nested_function_and_class_calls(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": """
def outer():
    def nested():
        target()
    class Nested:
        target()

def target():
    pass
""",
        },
    )

    outer = _identity(graph, "src/a.py", "outer")

    assert not [item for item in graph.call_resolutions if item.caller == outer]


def test_same_owner_unique_resolution(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": """
class Owner:
    def run(self):
        self.target()

    def target(self):
        pass
""",
        },
    )

    caller = _identity(graph, "src/a.py", "Owner.run")
    target = _identity(graph, "src/a.py", "Owner.target")
    record = next(item for item in graph.call_resolutions if item.caller == caller)

    assert record.reason == "same_owner"
    assert record.target == target
    assert graph.has_edge("call", caller, target)


def test_same_file_unique_resolution(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {"src/a.py": "def caller():\n    target()\n\ndef target():\n    pass\n"},
    )

    caller = _identity(graph, "src/a.py", "caller")
    target = _identity(graph, "src/a.py", "target")
    record = next(item for item in graph.call_resolutions if item.caller == caller)

    assert record.reason == "same_file"
    assert record.target == target


def test_import_qualified_unique_resolution(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": "import pkg.helper as helper\n\ndef caller():\n    helper.target()\n",
            "pkg/helper.py": "def target():\n    pass\n",
        },
    )

    caller = _identity(graph, "src/a.py", "caller")
    target = _identity(graph, "pkg/helper.py", "target")
    record = next(item for item in graph.call_resolutions if item.caller == caller)

    assert record.reason == "imported_module"
    assert record.target == target


def test_ambiguous_same_file_call_creates_no_edge(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": """
def caller():
    target()

def target():
    return 1

def target():
    return 2
""",
        },
    )

    caller = _identity(graph, "src/a.py", "caller")
    record = next(item for item in graph.call_resolutions if item.caller == caller)

    assert record.reason == "ambiguous"
    assert record.target is None
    assert graph.out_degree(caller, "call") == 0


def test_external_import_creates_no_call_or_import_edge(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": "import external.helper as helper\n\ndef caller():\n    helper.target()\n",
            "src/elsewhere.py": "def target():\n    pass\n",
        },
    )

    caller = _identity(graph, "src/a.py", "caller")
    record = next(item for item in graph.call_resolutions if item.caller == caller)

    assert record.reason == "unresolved"
    assert record.target is None
    assert not graph.import_forward_edges


def test_dotted_import_does_not_overresolve_shorter_package_qualifier(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": "import pkg.helper\n\ndef caller():\n    pkg.target()\n",
            "pkg/helper.py": "def target():\n    pass\n",
        },
    )

    caller = _identity(graph, "src/a.py", "caller")
    record = next(item for item in graph.call_resolutions if item.caller == caller)

    assert record.reason == "unresolved"
    assert record.target is None


def test_relative_local_import_resolution(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "pkg/a.py": "from .helper import target\n\ndef caller():\n    target()\n",
            "pkg/helper.py": "def target():\n    pass\n",
        },
    )

    caller = _identity(graph, "pkg/a.py", "caller")
    target = _identity(graph, "pkg/helper.py", "target")
    record = next(item for item in graph.call_resolutions if item.caller == caller)

    assert record.reason == "imported_module"
    assert record.target == target


def test_relative_import_beyond_top_level_is_unresolved(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "pkg/a.py": "from ..helper import target\n\ndef caller():\n    target()\n",
            "helper.py": "def target():\n    pass\n",
        },
    )

    caller = _identity(graph, "pkg/a.py", "caller")
    record = next(item for item in graph.call_resolutions if item.caller == caller)

    assert record.reason == "unresolved"
    assert record.target is None


def test_recursive_call_is_recorded_as_self_loop_rejected(tmp_path: Path):
    graph = _graph(tmp_path, {"src/a.py": "def recurse():\n    recurse()\n"})
    recurse = _identity(graph, "src/a.py", "recurse")
    record = next(item for item in graph.call_resolutions if item.caller == recurse)

    assert record.reason == "self_loop_rejected"
    assert record.target is None
    assert graph.out_degree(recurse, "call") == 0


def test_reverse_call_is_exact_inversion(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {"src/a.py": "def caller():\n    target()\n\ndef target():\n    pass\n"},
    )

    assert set(graph.iter_edges("reverse_call")) == {
        (target, source) for source, target in graph.iter_edges("call")
    }


def test_same_owner_invariants_do_not_cross_owner_or_file(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": "class A:\n    def one(self):\n        pass\n\nclass B:\n    def two(self):\n        pass\n",
            "src/b.py": "class A:\n    def three(self):\n        pass\n",
        },
    )

    a_one = _identity(graph, "src/a.py", "A.one")
    b_two = _identity(graph, "src/a.py", "B.two")
    other = _identity(graph, "src/b.py", "A.three")

    assert not graph.has_edge("same_owner", a_one, b_two)
    assert not graph.has_edge("same_owner", a_one, other)
    assert graph.validate().ok


def test_same_file_invariants_exclude_self_and_other_files(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": "def one():\n    pass\n\ndef two():\n    pass\n",
            "src/b.py": "def three():\n    pass\n",
        },
    )

    one = _identity(graph, "src/a.py", "one")
    two = _identity(graph, "src/a.py", "two")
    three = _identity(graph, "src/b.py", "three")

    assert graph.targets(one, "same_file") == (two,)
    assert not graph.has_edge("same_file", one, one)
    assert not graph.has_edge("same_file", one, three)


def test_structural_support_uses_fixed_denominator_five(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {"src/a.py": "def caller():\n    target()\n\ndef target():\n    pass\n"},
    )
    caller = _identity(graph, "src/a.py", "caller")
    target = _identity(graph, "src/a.py", "target")
    stage_one = [_result(graph, caller, MAX_HYBRID_RRF_SCORE)]
    retriever = _retriever(graph, stage_one, variant="V1-B")

    result = next(item for item in retriever.rerank_stage_one(stage_one, top_k=None) if candidate_identity(item.chunk) == target)
    components = result.explanation["relation_support"]

    assert result.explanation["structural_denominator"] == 5
    assert result.explanation["structural_support"] == pytest.approx(sum(components.values()) / 5)


def test_degree_normalized_propagation(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {"src/a.py": "def seed():\n    pass\n\ndef first():\n    pass\n\ndef second():\n    pass\n"},
    )
    seed = _identity(graph, "src/a.py", "seed")
    first = _identity(graph, "src/a.py", "first")
    second = _identity(graph, "src/a.py", "second")

    support = propagate_relation_supports(graph, {seed: 1.0}, [seed])

    assert graph.out_degree(seed, "same_file") == 2
    assert support["same_file"][first] == pytest.approx(0.5)
    assert support["same_file"][second] == pytest.approx(0.5)


def test_active_test_candidate_receives_negative_role_signal(tmp_path: Path):
    graph = _graph(tmp_path, {"tests/test_a.py": "def test_case():\n    pass\n"})
    test_id = _identity(graph, "tests/test_a.py", "test_case")
    stage_one = [_result(graph, test_id, MAX_HYBRID_RRF_SCORE)]
    result = _retriever(graph, stage_one).rerank_stage_one(stage_one, top_k=1)[0]

    assert result.explanation["active"] is True
    assert result.explanation["role_signal"] == -1.0
    assert result.explanation["role_contribution"] == pytest.approx(-0.2)


def test_inactive_candidate_has_zero_role_contribution(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/seed.py": "def seed():\n    pass\n",
            "src/inactive.py": "def inactive():\n    pass\n",
        },
    )
    seed = _identity(graph, "src/seed.py", "seed")
    inactive = _identity(graph, "src/inactive.py", "inactive")
    stage_one = [_result(graph, seed, MAX_HYBRID_RRF_SCORE)]
    results = _retriever(graph, stage_one).rerank_stage_one(stage_one, top_k=None)
    result = next(item for item in results if candidate_identity(item.chunk) == inactive)

    assert result.explanation["active"] is False
    assert result.explanation["role_signal"] == 1.0
    assert result.explanation["role_contribution"] == 0.0


def test_b0_top1_top5_order_equals_frozen_hybrid_rrf(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {"src/a.py": "def a():\n    pass\n\ndef b():\n    pass\n\ndef c():\n    pass\n"},
    )
    identities = [_identity(graph, "src/a.py", symbol) for symbol in ("a", "b", "c")]
    chunks = [graph.nodes[identity] for identity in identities]
    hybrid = reciprocal_rank_fusion(
        {
            "bm25": [_raw_result(chunks[0], 3.0), _raw_result(chunks[1], 2.0), _raw_result(chunks[2], 1.0)],
            "dense": [_raw_result(chunks[2], 0.9), _raw_result(chunks[1], 0.8), _raw_result(chunks[0], 0.7)],
        }
    )
    b0 = _retriever(graph, hybrid, variant="B0")

    for top_k in (1, 5):
        observed = b0.rerank_stage_one(hybrid, top_k=top_k)
        assert [candidate_identity(item.chunk) for item in observed] == [
            candidate_identity(item.chunk) for item in hybrid[:top_k]
        ]
        assert [item.score for item in observed] == [item.score for item in hybrid[:top_k]]


def test_graph_and_v1_ranking_are_deterministic(tmp_path: Path):
    index = _index(
        tmp_path,
        {"src/a.py": "def caller():\n    target()\n\ndef target():\n    pass\n"},
    )
    first_graph = build_structure_graph(index)
    second_graph = build_structure_graph(index)
    caller = _identity(first_graph, "src/a.py", "caller")
    stage_one = [_result(first_graph, caller, MAX_HYBRID_RRF_SCORE)]
    retriever = _retriever(first_graph, stage_one)

    first = retriever.rerank_stage_one(stage_one, top_k=None)
    second = retriever.rerank_stage_one(stage_one, top_k=None)

    assert first_graph.deterministic_signature() == second_graph.deterministic_signature()
    assert [(candidate_identity(item.chunk), item.score) for item in first] == [
        (candidate_identity(item.chunk), item.score) for item in second
    ]


def test_tie_break_prefers_frozen_hybrid_rank(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": "def a():\n    pass\n",
            "src/b.py": "def b():\n    pass\n",
        },
    )
    a = _identity(graph, "src/a.py", "a")
    b = _identity(graph, "src/b.py", "b")
    stage_one = [
        _result(graph, b, MAX_HYBRID_RRF_SCORE),
        _result(graph, a, MAX_HYBRID_RRF_SCORE),
    ]

    results = _retriever(graph, stage_one).rerank_stage_one(stage_one, top_k=None)

    assert [candidate_identity(item.chunk) for item in results] == [b, a]


def test_missing_hybrid_rank_tie_break_uses_candidate_identity(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": "def a():\n    pass\n",
            "src/b.py": "def b():\n    pass\n",
            "src/seed.py": "def seed():\n    pass\n",
        },
    )
    a = _identity(graph, "src/a.py", "a")
    b = _identity(graph, "src/b.py", "b")
    seed = _identity(graph, "src/seed.py", "seed")
    stage_one = [_result(graph, seed, MAX_HYBRID_RRF_SCORE)]

    results = _retriever(graph, stage_one).rerank_stage_one(stage_one, top_k=None)
    inactive = [candidate_identity(item.chunk) for item in results if item.explanation["active"] is False]

    assert inactive == [a, b]


def test_candidate_universe_is_unchanged(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": "import os\n\nclass A:\n    def one(self):\n        pass\n\ndef two():\n    pass\n"
        },
    )
    seed = next(iter(sorted(graph.nodes)))
    stage_one = [_result(graph, seed, MAX_HYBRID_RRF_SCORE)]
    results = _retriever(graph, stage_one).rerank_stage_one(stage_one, top_k=None)

    assert len(graph.nodes) == len(_retriever(graph, stage_one).index.chunks)
    assert {candidate_identity(item.chunk) for item in results} == set(graph.nodes)


def test_relation_ablation_only_zeroes_named_relation(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {"src/a.py": "def caller():\n    target()\n\ndef target():\n    pass\n"},
    )
    caller = _identity(graph, "src/a.py", "caller")
    target = _identity(graph, "src/a.py", "target")
    stage_one = [_result(graph, caller, MAX_HYBRID_RRF_SCORE)]
    full = _retriever(graph, stage_one, variant="V1").rerank_stage_one(stage_one, top_k=None)
    ablated = _retriever(graph, stage_one, variant="V1-call").rerank_stage_one(stage_one, top_k=None)
    full_target = next(item for item in full if candidate_identity(item.chunk) == target)
    ablated_target = next(item for item in ablated if candidate_identity(item.chunk) == target)

    assert full_target.explanation["relation_support"]["call"] > 0
    assert ablated_target.explanation["relation_support"]["call"] == 0
    for relation in ("reverse_call", "import_module", "same_owner", "same_file"):
        assert ablated_target.explanation["relation_support"][relation] == full_target.explanation["relation_support"][relation]
    assert ablated_target.explanation["structural_denominator"] == 5


def test_phase7c1_runner_refuses_test90_before_reading(tmp_path: Path):
    with pytest.raises(ValueError, match="refuses Test90"):
        load_phase7c1_dev30(tmp_path / "test.jsonl")


def test_call_resolution_reason_vocabulary_is_frozen():
    assert CALL_RESOLUTION_REASONS == (
        "same_owner",
        "same_file",
        "imported_module",
        "ambiguous",
        "unresolved",
        "self_loop_rejected",
    )


class _StaticStageOne:
    def __init__(self, results: list[RetrievalResult]):
        self.results = results

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        return self.results[:top_k]


def _index(tmp_path: Path, files: dict[str, str]) -> RepoIndex:
    for relative, source in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source.lstrip("\n"), encoding="utf-8")
    return RepoIndex.build(tmp_path)


def _graph(tmp_path: Path, files: dict[str, str]):
    return build_structure_graph(_index(tmp_path, files))


def _identity(graph, file_path: str, symbol: str):
    matches = [
        identity
        for identity, chunk in graph.nodes.items()
        if chunk.file_path == file_path and chunk.symbol == symbol
    ]
    assert len(matches) == 1, (file_path, symbol, matches)
    return matches[0]


def _result(graph, identity, score: float) -> RetrievalResult:
    return _raw_result(graph.nodes[identity], score)


def _raw_result(chunk, score: float) -> RetrievalResult:
    return RetrievalResult(chunk=chunk, score=score, explanation={"rrf_score": score})


def _retriever(graph, stage_one: list[RetrievalResult], variant: str = "V1") -> RepoContextV1Retriever:
    index = RepoIndex(Path("."), list(graph.nodes.values()))
    return RepoContextV1Retriever(
        index,
        parameters=PARAMETERS,
        variant=variant,
        graph=graph,
        stage_one=_StaticStageOne(stage_one),
    )
