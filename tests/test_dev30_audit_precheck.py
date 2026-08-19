from __future__ import annotations

from pathlib import Path

from repo_context.dataset.audit import (
    HUMAN_FIELDS,
    HUMAN_PENDING_VALUE,
    UNSUPPORTED_SYMBOL_LANGUAGE,
    build_audit_row,
)
from repo_context.dataset.schema import (
    SCHEMA_VERSION,
    ChangedFile,
    DatasetInstance,
    DifficultyMetadata,
    GoldSymbol,
    PatchMetadata,
)
from repo_context.dataset.swebench import normalize_query

ROOT = Path(__file__).resolve().parents[1]


def test_audit_human_fields_remain_pending():
    row = build_audit_row(_complete_instance())

    assert set(row["human"]) == set(HUMAN_FIELDS)
    assert all(value == HUMAN_PENDING_VALUE for value in row["human"].values())


def test_audit_module_does_not_depend_on_retrieval_execution():
    content = (ROOT / "repo_context" / "dataset" / "audit.py").read_text(encoding="utf-8")

    for forbidden in (
        "RandomRetriever",
        "PathRetriever",
        "BM25Retriever",
        "DenseRetriever",
        "HybridRetriever",
        "StructureAwareRetriever",
        "evaluate_methods",
        "repo_context.retrievers",
        "repo_context.dense",
        "repo_context.hybrid",
    ):
        assert forbidden not in content


def test_audit_edge_flags_partial_multifile_no_base_and_non_python():
    instance = _complete_instance(
        gold_edit_files=["src/a.py", "src/b.py"],
        changed_files=[
            ChangedFile("src/a.py", "src/a.py", "modified"),
            ChangedFile("src/b.py", "src/b.py", "modified"),
            ChangedFile("setup.cfg", "setup.cfg", "modified"),
        ],
        difficulty=DifficultyMetadata(multi_file=True),
        patch_metadata=PatchMetadata(no_base_symbol_edits=1, symbol_unavailable_edits=1),
        symbol_gold_status="partial",
    )

    row = build_audit_row(instance)

    assert row["edge_flags"]["partial_symbol_gold"] is True
    assert row["edge_flags"]["multi_file"] is True
    assert row["edge_flags"]["no_base_symbol"] is True
    assert row["edge_flags"]["symbol_unavailable"] is True
    assert row["edge_flags"]["non_python_changed_file"] is True
    assert row["details"]["high_priority_review"] is True


def test_audit_query_provenance_uses_frozen_normalization():
    problem_statement = " Fix behavior  \n\nline with trailing spaces   \n"
    normalized = normalize_query(problem_statement)
    ok_instance = _complete_instance(problem_statement=problem_statement, query=normalized)
    leaked_instance = _complete_instance(problem_statement=problem_statement, query=normalized + "\npatch detail")

    ok_row = build_audit_row(ok_instance)
    leaked_row = build_audit_row(leaked_instance)

    assert ok_row["automated"]["query_provenance_ok"] is True
    assert ok_row["details"]["query_provenance"]["source"] == "normalize_query(problem_statement)"
    assert leaked_row["automated"]["query_provenance_ok"] is False


def test_audit_distinguishes_non_python_unresolved_from_python_mapping_bug():
    instance = _complete_instance(
        gold_edit_symbols=[],
        changed_files=[
            ChangedFile("src/a.py", "src/a.py", "modified"),
            ChangedFile("setup.cfg", "setup.cfg", "modified"),
        ],
        patch_metadata=PatchMetadata(
            unresolved_hunks=1,
            unresolved_symbols=1,
            symbol_unavailable_edits=1,
            unresolved_reasons=[UNSUPPORTED_SYMBOL_LANGUAGE],
        ),
        symbol_gold_status="unavailable",
    )

    row = build_audit_row(instance)
    details = row["details"]["symbol_status_consistency"]

    assert row["automated"]["symbol_status_consistency_ok"] is True
    assert details["unsupported_symbol_language_unresolved"] == 1
    assert details["possible_python_mapping_unresolved"] == 0
    assert row["edge_flags"]["unresolved"] is True
    assert row["edge_flags"]["non_python_changed_file"] is True


def test_audit_precheck_does_not_mutate_dataset_instance():
    instance = _complete_instance()
    before = instance.to_json()

    build_audit_row(instance)

    assert instance.to_json() == before


def _complete_instance(
    *,
    problem_statement: str = "Fix foo behavior",
    query: str | None = None,
    gold_edit_files: list[str] | None = None,
    changed_files: list[ChangedFile] | None = None,
    gold_edit_symbols: list[GoldSymbol] | None = None,
    difficulty: DifficultyMetadata | None = None,
    patch_metadata: PatchMetadata | None = None,
    symbol_gold_status: str = "complete",
) -> DatasetInstance:
    return DatasetInstance(
        schema_version=SCHEMA_VERSION,
        instance_id="owner__project-1",
        source="swe-bench",
        repo="owner/project",
        base_commit="abc123",
        issue_title="Fix foo behavior",
        problem_statement=problem_statement,
        query=query if query is not None else normalize_query(problem_statement),
        gold_edit_files=gold_edit_files or ["src/a.py"],
        changed_files=changed_files or [ChangedFile("src/a.py", "src/a.py", "modified")],
        gold_edit_symbols=gold_edit_symbols
        if gold_edit_symbols is not None
        else [GoldSymbol("src/a.py", "foo", "function", 1, 3)],
        difficulty=difficulty or DifficultyMetadata(),
        patch_metadata=patch_metadata or PatchMetadata(),
        symbol_gold_status=symbol_gold_status,
    )
