from pathlib import Path

import pytest

from repo_context.dataset.schema import DatasetInstance, GoldSymbol
from repo_context.evaluation.evaluator import EvaluationCase, evaluate_method
from repo_context.evaluation.metrics import (
    RetrievedChunk,
    aggregate_evaluation_records,
    candidate_fingerprint,
    compute_candidate_file_coverage,
    compute_candidate_symbol_coverage,
    compute_file_metrics,
    compute_symbol_metrics,
)
from repo_context.index import RepoIndex
from repo_context.schema import CodeChunk


def test_file_hit_rank_two_sets_hit_and_mrr():
    metrics = compute_file_metrics(
        [
            _retrieved("src/other.py"),
            _retrieved("src/target.py"),
            _retrieved("src/more.py"),
        ],
        ["src/target.py"],
    )

    assert metrics["FileHit@1"] == 0.0
    assert metrics["FileHit@3"] == 1.0
    assert metrics["FileMRR@5"] == pytest.approx(0.5)


def test_duplicate_file_chunks_do_not_inflate_file_recall():
    metrics = compute_file_metrics(
        [
            _retrieved("src/a.py", "A.foo", "method"),
            _retrieved("src/a.py", "A.bar", "method"),
            _retrieved("src/c.py", "C.baz", "method"),
        ],
        ["src/a.py", "src/b.py"],
    )

    assert metrics["FileRecall@3"] == pytest.approx(0.5)


def test_multi_file_gold_recall_counts_unique_gold_files():
    metrics = compute_file_metrics([_retrieved("src/a.py")], ["src/a.py", "src/b.py"])

    assert metrics["FileRecall@1"] == pytest.approx(0.5)


def test_exact_symbol_match_hits():
    metrics = compute_symbol_metrics(
        [_retrieved("src/a.py", "A.foo", "method")],
        [_gold("src/a.py", "A.foo", "method")],
    )

    assert metrics["SymbolHit@1"] == 1.0
    assert metrics["SymbolRecall@1"] == 1.0


def test_parent_class_is_not_exact_symbol_hit():
    metrics = compute_symbol_metrics(
        [_retrieved("src/a.py", "A", "class")],
        [_gold("src/a.py", "A.foo", "method")],
    )

    assert metrics["SymbolHit@1"] == 0.0
    assert metrics["SymbolMRR@5"] == 0.0


def test_same_symbol_name_different_file_is_not_symbol_hit():
    metrics = compute_symbol_metrics(
        [_retrieved("src/b.py", "A.foo", "method")],
        [_gold("src/a.py", "A.foo", "method")],
    )

    assert metrics["SymbolHit@1"] == 0.0


def test_same_symbol_and_file_wrong_chunk_type_is_not_symbol_hit():
    metrics = compute_symbol_metrics(
        [_retrieved("src/a.py", "A.foo", "function")],
        [_gold("src/a.py", "A.foo", "method")],
    )

    assert metrics["SymbolHit@1"] == 0.0


def test_multi_symbol_gold_recall_counts_unique_symbols():
    metrics = compute_symbol_metrics(
        [_retrieved("src/a.py", "A.foo", "method")],
        [
            _gold("src/a.py", "A.foo", "method"),
            _gold("src/a.py", "A.bar", "method"),
        ],
    )

    assert metrics["SymbolRecall@1"] == pytest.approx(0.5)


def test_partial_and_unavailable_are_excluded_from_main_symbol_aggregate():
    records = [
        _record("complete", {"SymbolHit@1": 1.0, "SymbolMRR@5": 1.0}),
        _record("partial", {"SymbolHit@1": 0.0, "SymbolMRR@5": 0.0}),
        _record("unavailable", {"SymbolHit@1": 0.0, "SymbolMRR@5": 0.0}),
    ]

    aggregate = aggregate_evaluation_records(records)

    assert aggregate["symbol_complete"]["task_count"] == 1
    assert aggregate["symbol_complete"]["SymbolHit@1"] == 1.0
    assert aggregate["symbol_partial"]["task_count"] == 1
    assert aggregate["symbol_unavailable"]["task_count"] == 1


def test_candidate_coverage_aggregate_excludes_empty_gold_from_coverage_denominators():
    aggregate = aggregate_evaluation_records(
        [
            {
                "gold_edit_files": [],
                "file_metrics": {},
                "symbol_gold_status": "unavailable",
                "symbol_metrics": {},
                "difficulty": {"explicit_file": False, "explicit_symbol": False, "multi_file": False},
                "candidate_file_coverage": {
                    "gold_file_count": 0,
                    "candidate_file_coverage": None,
                    "file_candidate_coverage_complete": None,
                },
                "candidate_symbol_coverage": {
                    "gold_symbol_count": 0,
                    "candidate_symbol_coverage": None,
                    "symbol_candidate_coverage_complete": None,
                },
            }
        ]
    )

    unavailable = aggregate["candidate_coverage"]["symbol_unavailable"]
    assert unavailable["task_count"] == 1
    assert unavailable["applicable_task_count"] == 0
    assert unavailable["fully_covered_tasks"] == 0
    assert unavailable["incomplete_tasks"] == 0
    assert unavailable["mean_coverage"] is None


def test_no_hit_mrr_is_zero():
    metrics = compute_symbol_metrics(
        [_retrieved("src/a.py", "A.bar", "method")],
        [_gold("src/a.py", "A.foo", "method")],
    )

    assert metrics["SymbolMRR@5"] == 0.0


def test_candidate_file_coverage_finds_gold_file():
    coverage = compute_candidate_file_coverage([_chunk("src/a.py")], ["src/a.py"])

    assert coverage["gold_file_count"] == 1
    assert coverage["candidate_covered_gold_file_count"] == 1
    assert coverage["candidate_file_coverage"] == 1.0
    assert coverage["file_candidate_coverage_complete"] is True


def test_candidate_file_coverage_handles_multi_file_partial_coverage():
    coverage = compute_candidate_file_coverage([_chunk("src/a.py")], ["src/a.py", "src/b.py"])

    assert coverage["candidate_file_coverage"] == pytest.approx(0.5)
    assert coverage["file_candidate_coverage_complete"] is False
    assert coverage["missing_gold_files"] == ["src/b.py"]


def test_candidate_file_coverage_empty_gold_is_not_applicable():
    coverage = compute_candidate_file_coverage([_chunk("src/a.py")], [])

    assert coverage["candidate_file_coverage"] is None
    assert coverage["file_candidate_coverage_complete"] is None


def test_candidate_symbol_coverage_exact_identity_exists():
    coverage = compute_candidate_symbol_coverage(
        [_chunk("src/a.py", "A.foo", "method")],
        [_gold("src/a.py", "A.foo", "method")],
    )

    assert coverage["candidate_symbol_coverage"] == 1.0
    assert coverage["symbol_candidate_coverage_complete"] is True


def test_candidate_symbol_coverage_empty_gold_is_not_applicable():
    coverage = compute_candidate_symbol_coverage([_chunk("src/a.py", "A.foo", "method")], [])

    assert coverage["candidate_symbol_coverage"] is None
    assert coverage["symbol_candidate_coverage_complete"] is None


def test_candidate_symbol_coverage_parent_class_is_not_method_coverage():
    coverage = compute_candidate_symbol_coverage(
        [_chunk("src/a.py", "A", "class")],
        [_gold("src/a.py", "A.foo", "method")],
    )

    assert coverage["candidate_symbol_coverage"] == 0.0
    assert coverage["symbol_candidate_coverage_complete"] is False


def test_candidate_symbol_coverage_rejects_wrong_file_and_wrong_chunk_type():
    wrong_file = compute_candidate_symbol_coverage(
        [_chunk("src/b.py", "A.foo", "method")],
        [_gold("src/a.py", "A.foo", "method")],
    )
    wrong_type = compute_candidate_symbol_coverage(
        [_chunk("src/a.py", "A.foo", "function")],
        [_gold("src/a.py", "A.foo", "method")],
    )

    assert wrong_file["candidate_symbol_coverage"] == 0.0
    assert wrong_type["candidate_symbol_coverage"] == 0.0


def test_candidate_fingerprint_is_independent_of_candidate_ordering():
    candidates = [
        _chunk("src/b.py", "B.foo", "method", 5, 7),
        _chunk("src/a.py", "A", "class", 1, 3),
    ]

    assert candidate_fingerprint(candidates) == candidate_fingerprint(list(reversed(candidates)))


def test_candidate_fingerprint_changes_when_identity_changes():
    original = [_chunk("src/a.py", "A.foo", "method", 1, 3)]
    changed = [_chunk("src/a.py", "A.foo", "method", 1, 4)]

    assert candidate_fingerprint(original) != candidate_fingerprint(changed)


def test_same_evaluation_case_has_identical_fingerprint_across_methods():
    candidates = [
        _chunk("src/a.py", "A.foo", "method", 1, 3),
        _chunk("src/b.py", "B", "class", 1, 4),
    ]
    index = RepoIndex(repo_root=Path("."), chunks=candidates)
    instance = DatasetInstance(
        schema_version="0.2",
        instance_id="fixture-eval",
        source="unit-test",
        repo="local/repo",
        base_commit="abc123",
        problem_statement="Find A.foo",
        query="Find A.foo",
        gold_edit_files=["src/a.py"],
        gold_edit_symbols=[_gold("src/a.py", "A.foo", "method")],
        symbol_gold_status="complete",
    )
    case = EvaluationCase(
        instance=instance,
        repo_path=Path("."),
        candidates=candidates,
        index=index,
        candidate_fingerprint=candidate_fingerprint(candidates),
        candidate_file_coverage=compute_candidate_file_coverage(candidates, instance.gold_edit_files),
        candidate_symbol_coverage=compute_candidate_symbol_coverage(candidates, instance.gold_edit_symbols),
    )

    records = [evaluate_method(case, method, top_k=2) for method in ["random", "path", "bm25", "structure"]]

    assert len({record["candidate_fingerprint"] for record in records}) == 1
    assert len({record["candidate_count"] for record in records}) == 1


def _retrieved(file_path: str, symbol: str = "", chunk_type: str = "file") -> RetrievedChunk:
    return RetrievedChunk(file_path=file_path, symbol=symbol, chunk_type=chunk_type, start_line=1, end_line=3)


def _gold(file_path: str, symbol: str, symbol_type: str) -> GoldSymbol:
    return GoldSymbol(file=file_path, symbol=symbol, symbol_type=symbol_type, start_line=1, end_line=3)


def _record(symbol_status: str, symbol_metrics: dict[str, float]) -> dict:
    return {
        "gold_edit_files": ["src/a.py"],
        "file_metrics": {"FileHit@1": 1.0, "FileMRR@5": 1.0},
        "symbol_gold_status": symbol_status,
        "symbol_metrics": symbol_metrics if symbol_status == "complete" else {},
        "difficulty": {"explicit_file": False, "explicit_symbol": False, "multi_file": False},
    }


def _chunk(
    file_path: str,
    symbol: str = "",
    chunk_type: str = "file",
    start_line: int = 1,
    end_line: int = 3,
) -> CodeChunk:
    return CodeChunk(
        chunk_id=f"{file_path}:{symbol}:{chunk_type}:{start_line}:{end_line}",
        file_path=file_path,
        chunk_type=chunk_type,
        symbol=symbol,
        start_line=start_line,
        end_line=end_line,
        text=symbol or file_path,
        metadata={},
    )
