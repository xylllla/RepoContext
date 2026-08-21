from __future__ import annotations

from pathlib import Path

import pytest

from repo_context.dataset.schema import DatasetInstance, GoldSymbol
from repo_context.evaluation.evaluator import EvaluationCase
from repo_context.evaluation.metrics import candidate_fingerprint, compute_candidate_file_coverage, compute_candidate_symbol_coverage
from repo_context.evaluation.phase7a import (
    build_rank_matrix,
    classify_diagnostic_categories,
    verify_candidate_fairness,
    assert_no_test90_input,
)
from repo_context.index import RepoIndex
from repo_context.retrievers import StructureAwareRetriever
from repo_context.schema import CodeChunk


def test_rank_matrix_records_null_for_missing_gold_and_handles_multifile():
    results = {
        "bm25": {
            "tasks": [
                _task(
                    "case-1",
                    gold_files=["src/a.py", "src/b.py"],
                    retrieved=[_retrieved(1, "src/a.py"), _retrieved(2, "src/other.py")],
                )
            ]
        }
    }

    rows = build_rank_matrix(results)

    assert rows[0]["methods"]["bm25"]["best_gold_file_rank"] == 1
    assert rows[0]["methods"]["bm25"]["all_gold_file_ranks"] == [
        {"file": "src/a.py", "rank": 1},
        {"file": "src/b.py", "rank": None},
    ]


def test_rank_matrix_only_reports_symbol_ranks_for_complete_gold():
    complete = _task(
        "complete",
        symbol_gold_status="complete",
        gold_symbols=[_gold("src/a.py", "A.foo", "method")],
        retrieved=[_retrieved(1, "src/a.py", "A.foo", "method")],
    )
    partial = _task(
        "partial",
        symbol_gold_status="partial",
        gold_symbols=[_gold("src/a.py", "A.foo", "method")],
        retrieved=[_retrieved(1, "src/a.py", "A.foo", "method")],
    )

    rows = build_rank_matrix({"structure": {"tasks": [complete, partial]}})

    assert rows[0]["methods"]["structure"]["best_gold_symbol_rank"] == 1
    assert rows[1]["methods"]["structure"]["best_gold_symbol_rank"] is None
    assert rows[1]["methods"]["structure"]["all_gold_symbol_ranks"] is None


def test_diagnostic_categories_use_file_hit_at_5():
    rows = [
        _rank_row("structure-win", bm25=None, dense=None, hybrid=None, structure=3),
        _rank_row("bm25-hurt", bm25=2, dense=None, hybrid=None, structure=None),
        _rank_row("dense-win", bm25=None, dense=1, hybrid=None, structure=None),
        _rank_row("hybrid-win", bm25=None, dense=None, hybrid=4, structure=None),
        _rank_row("all-fail", bm25=None, dense=None, hybrid=None, structure=None),
    ]

    categories = classify_diagnostic_categories(rows)

    assert categories["repocontext_wins_over_bm25"] == ["structure-win"]
    assert categories["repocontext_unique_helpful"] == ["structure-win"]
    assert categories["repocontext_hurt_relative_to_bm25"] == ["bm25-hurt"]
    assert categories["dense_wins_over_repocontext"] == ["dense-win"]
    assert categories["hybrid_wins_over_repocontext"] == ["hybrid-win"]
    assert categories["all_major_method_failure"] == ["all-fail"]


def test_candidate_fairness_detects_fingerprint_mismatch():
    results = {
        "bm25": {"tasks": [{"instance_id": "x", "candidate_count": 2, "candidate_fingerprint": "a"}]},
        "structure": {"tasks": [{"instance_id": "x", "candidate_count": 2, "candidate_fingerprint": "b"}]},
    }

    fairness = verify_candidate_fairness(results)

    assert fairness["ok"] is False
    assert fairness["mismatch_count"] == 1


def test_structure_score_decomposition_matches_retrieval_score_and_ranking():
    chunks = [
        _chunk("src/b.py", "beta", text="def beta():\n    return target"),
        _chunk("src/a.py", "alpha", text="def alpha():\n    return other"),
    ]
    retriever = StructureAwareRetriever(RepoIndex(Path("."), chunks))

    retrieved = retriever.retrieve("target beta", top_k=2)
    by_decomposition = sorted(
        chunks,
        key=lambda chunk: (
            -retriever.score_decomposition("target beta", chunk)["final_score"],
            (chunk.file_path, chunk.symbol, chunk.chunk_type, chunk.start_line, chunk.end_line),
        ),
    )

    assert [result.chunk for result in retrieved] == by_decomposition
    assert retrieved[0].score == pytest.approx(
        retriever.score_decomposition("target beta", retrieved[0].chunk)["final_score"]
    )


def test_phase7a_runner_refuses_test_split(tmp_path: Path):
    path = tmp_path / "test.jsonl"
    path.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="refuses Test90"):
        assert_no_test90_input(path)


def _task(
    instance_id: str,
    *,
    gold_files: list[str] | None = None,
    gold_symbols: list[GoldSymbol] | None = None,
    symbol_gold_status: str = "unavailable",
    retrieved: list[dict] | None = None,
) -> dict:
    return {
        "instance_id": instance_id,
        "repo": "owner/repo",
        "gold_edit_files": gold_files if gold_files is not None else ["src/a.py"],
        "gold_edit_symbols": [symbol.to_dict() for symbol in gold_symbols or []],
        "symbol_gold_status": symbol_gold_status,
        "difficulty": {"explicit_file": False, "explicit_symbol": False, "multi_file": len(gold_files or []) > 1},
        "retrieved": retrieved or [],
    }


def _rank_row(instance_id: str, *, bm25: int | None, dense: int | None, hybrid: int | None, structure: int | None) -> dict:
    return {
        "instance_id": instance_id,
        "methods": {
            "bm25": {"best_gold_file_rank": bm25},
            "dense_coderank": {"best_gold_file_rank": dense},
            "hybrid_rrf": {"best_gold_file_rank": hybrid},
            "structure": {"best_gold_file_rank": structure},
        },
    }


def _retrieved(rank: int, file_path: str, symbol: str = "", chunk_type: str = "file") -> dict:
    return {"rank": rank, "file": file_path, "symbol": symbol, "chunk_type": chunk_type}


def _gold(file_path: str, symbol: str, symbol_type: str) -> GoldSymbol:
    return GoldSymbol(file=file_path, symbol=symbol, symbol_type=symbol_type, start_line=1, end_line=3)


def _chunk(file_path: str, symbol: str, chunk_type: str = "function", text: str = "") -> CodeChunk:
    return CodeChunk(
        chunk_id=f"{file_path}:{symbol}:{chunk_type}:1:3",
        file_path=file_path,
        chunk_type=chunk_type,
        symbol=symbol,
        start_line=1,
        end_line=3,
        text=text or symbol,
        metadata={},
    )
