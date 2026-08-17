import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from repo_context.evaluation.evaluator import evaluate_methods
from repo_context.index import RepoIndex
from repo_context.retrievers import BM25Retriever, PathRetriever, RandomRetriever
from repo_context.schema import CodeChunk
from repo_context.text import BM25, tokenize


def test_tokenize_does_not_duplicate_simple_identifier():
    assert tokenize("password") == ["password"]


def test_tokenize_preserves_full_identifier_and_splits_acronym_camel_case():
    assert tokenize("URLValidator") == ["urlvalidator", "url", "validator"]


def test_tokenize_preserves_full_identifier_and_splits_snake_case():
    assert tokenize("foo_bar") == ["foo_bar", "foo", "bar"]


def test_tokenize_preserves_real_repeated_lexical_occurrences():
    assert tokenize("foo foo") == ["foo", "foo"]


def test_random_retriever_same_process_ranking_is_identical():
    index = RepoIndex(Path("."), _many_chunks())

    first = _headers(RandomRetriever(index, seed=42).retrieve("find alpha", top_k=8))
    second = _headers(RandomRetriever(index, seed=42).retrieve("find alpha", top_k=8))

    assert first == second


def test_random_retriever_is_independent_of_candidate_input_order():
    chunks = _many_chunks()
    forward = RepoIndex(Path("."), chunks)
    reversed_index = RepoIndex(Path("."), list(reversed(chunks)))

    assert _headers(RandomRetriever(forward, seed=42).retrieve("find alpha", top_k=8)) == _headers(
        RandomRetriever(reversed_index, seed=42).retrieve("find alpha", top_k=8)
    )


def test_random_retriever_cross_pythonhashseed_subprocess_is_identical():
    code = """
import json
from pathlib import Path
from repo_context.index import RepoIndex
from repo_context.retrievers import RandomRetriever
from repo_context.schema import CodeChunk
chunks = [
    CodeChunk(str(i), f"src/{i}.py", "function", f"f{i}", 1, 2, f"def f{i}(): pass", {})
    for i in range(12)
]
index = RepoIndex(Path("."), chunks)
results = RandomRetriever(index, seed=42).retrieve("find alpha", top_k=8)
print(json.dumps([r.chunk.chunk_id for r in results]))
"""

    first = _run_hashseed_subprocess(code, "1")
    second = _run_hashseed_subprocess(code, "987")

    assert first == second


def test_random_retriever_same_seed_identical_and_different_seed_changes_ranking():
    index = RepoIndex(Path("."), _many_chunks(20))

    seed_42 = _headers(RandomRetriever(index, seed=42).retrieve("find alpha", top_k=12))
    seed_42_again = _headers(RandomRetriever(index, seed=42).retrieve("find alpha", top_k=12))
    seed_7 = _headers(RandomRetriever(index, seed=7).retrieve("find alpha", top_k=12))

    assert seed_42 == seed_42_again
    assert seed_42 != seed_7


def test_path_retriever_uses_candidate_identity_tie_break():
    chunks = [
        _chunk("src/z.py", "Zed", "function"),
        _chunk("src/a.py", "Alpha", "function"),
    ]
    results = PathRetriever(RepoIndex(Path("."), chunks)).retrieve("no lexical overlap", top_k=2)

    assert [result.chunk.file_path for result in results] == ["src/a.py", "src/z.py"]


def test_path_retriever_overlap_semantics_survives_simple_token_fix():
    chunks = [
        _chunk("src/password.py", "PasswordChecker", "function"),
        _chunk("src/other.py", "Other", "function"),
    ]
    results = PathRetriever(RepoIndex(Path("."), chunks)).retrieve("password", top_k=2)

    assert results[0].chunk.file_path == "src/password.py"
    assert results[0].score == PathRetriever.PATH_WEIGHT + PathRetriever.SYMBOL_WEIGHT


def test_bm25_term_match_scores_above_absent_document():
    chunks = [
        _chunk("src/a.py", "Alpha", "function", text="alpha"),
        _chunk("src/b.py", "Beta", "function", text="beta"),
    ]
    results = BM25Retriever(RepoIndex(Path("."), chunks)).retrieve("alpha", top_k=2)

    assert results[0].chunk.file_path == "src/a.py"
    assert results[0].score > results[1].score


def test_bm25_term_frequency_increases_score_under_current_formula():
    bm25 = BM25(["alpha", "alpha alpha"])

    assert bm25.score("alpha", 1) > bm25.score("alpha", 0)


def test_bm25_document_length_normalization_prefers_shorter_equal_tf_doc():
    bm25 = BM25(["alpha", "alpha filler filler filler filler"])

    assert bm25.score("alpha", 0) > bm25.score("alpha", 1)


def test_bm25_idf_uses_corpus_document_frequency():
    bm25 = BM25(["alpha", "beta"])

    assert bm25.idf["alpha"] == pytest.approx(0.6931471805599453)
    expected_single = bm25.idf["alpha"] * 1 * 2.5 / (1 + 1.5)
    assert bm25.score("alpha", 0) == pytest.approx(expected_single)
    assert bm25.score("alpha alpha", 0) == pytest.approx(2 * bm25.score("alpha", 0))


def test_bm25_ignores_calls_metadata_when_term_is_absent_from_lexical_document():
    chunks = [
        _chunk(
            "src/a.py",
            "Alpha",
            "function",
            text="def alpha(): pass",
            metadata={"calls": ["hidden_dependency"], "imports": []},
        )
    ]
    result = BM25Retriever(RepoIndex(Path("."), chunks)).retrieve("hidden_dependency", top_k=1)[0]

    assert result.score == 0.0


def test_bm25_ignores_imports_metadata_when_term_is_absent_from_lexical_document():
    chunks = [
        _chunk(
            "src/a.py",
            "Alpha",
            "function",
            text="def alpha(): pass",
            metadata={"calls": [], "imports": ["hidden_dependency"]},
        )
    ]
    result = BM25Retriever(RepoIndex(Path("."), chunks)).retrieve("hidden_dependency", top_k=1)[0]

    assert result.score == 0.0


def test_bm25_matches_term_when_it_appears_in_chunk_text():
    chunks = [
        _chunk(
            "src/a.py",
            "Alpha",
            "function",
            text="def alpha():\n    return hidden_dependency()",
            metadata={"calls": [], "imports": []},
        )
    ]
    result = BM25Retriever(RepoIndex(Path("."), chunks)).retrieve("hidden_dependency", top_k=1)[0]

    assert result.score > 0.0


def test_bm25_retriever_uses_candidate_identity_tie_break():
    chunks = [
        _chunk("src/z.py", "Zed", "function", text="no match"),
        _chunk("src/a.py", "Alpha", "function", text="no match"),
    ]
    results = BM25Retriever(RepoIndex(Path("."), chunks)).retrieve("missingterm", top_k=2)

    assert [result.chunk.file_path for result in results] == ["src/a.py", "src/z.py"]


def test_bm25_method_config_indexes_only_lexical_chunk_fields():
    results = evaluate_methods([], ["bm25"], cache_dir=Path("."), seed=42)
    config = results["bm25"]["method_config"]

    assert config["indexed_fields"] == ["file_path", "chunk_type", "symbol", "text"]
    assert "imports" not in config["indexed_fields"]
    assert "calls" not in config["indexed_fields"]
    assert "not injected" in config["representation_note"]


def test_repocontext_alias_uses_canonical_structure_method_metadata():
    results = evaluate_methods([], ["structure", "repocontext"], cache_dir=Path("."), seed=42)

    for requested in ("structure", "repocontext"):
        assert results[requested]["requested_method"] == requested
        assert results[requested]["method"] == "structure"
        assert results[requested]["method_id"] == "structure"
        assert results[requested]["display_name"] == "RepoContext-v0"
        assert results[requested]["method_family"] == "structure-aware"
        assert results[requested]["method_config"]["method_id"] == "structure"


def _run_hashseed_subprocess(code: str, hashseed: str) -> list[str]:
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = hashseed
    result = subprocess.run(
        [sys.executable, "-c", code],
        text=True,
        capture_output=True,
        check=True,
        cwd=Path(__file__).resolve().parents[1],
        env=env,
    )
    return json.loads(result.stdout)


def _headers(results):
    return [result.chunk.compact_header() for result in results]


def _many_chunks(count: int = 12) -> list[CodeChunk]:
    return [_chunk(f"src/{i:02d}.py", f"f{i}", "function", text=f"def f{i}(): pass") for i in range(count)]


def _chunk(
    file_path: str,
    symbol: str,
    chunk_type: str,
    text: str = "",
    start_line: int = 1,
    end_line: int = 2,
    metadata: dict | None = None,
) -> CodeChunk:
    return CodeChunk(
        chunk_id=f"{file_path}:{symbol}:{chunk_type}:{start_line}:{end_line}",
        file_path=file_path,
        chunk_type=chunk_type,
        symbol=symbol,
        start_line=start_line,
        end_line=end_line,
        text=text or symbol,
        metadata=metadata if metadata is not None else {"imports": [], "calls": []},
    )
