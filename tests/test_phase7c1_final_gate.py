from __future__ import annotations

from pathlib import Path

from repo_context.dataset.schema import SCHEMA_VERSION, DatasetInstance
from repo_context.evaluation.phase7c1 import (
    build_import_task_audit,
    build_parse_failure_record,
)
from repo_context.index import RepoIndex
from repo_context.schema import CodeChunk
from repo_context.structure_graph import (
    applicable_resolved_import_modules,
    build_structure_graph,
    diagnose_graph_parse_failure,
    graph_signature_sha256,
    validate_import_semantics,
)


def test_parse_failure_diagnostic_preserves_path_and_exception_type(tmp_path: Path):
    path = tmp_path / "src/bad.py"
    path.parent.mkdir(parents=True)
    path.write_text("def broken(:\n    pass\n", encoding="utf-8")

    failure = diagnose_graph_parse_failure(path, "src/bad.py")

    assert failure is not None
    assert failure.file_path == "src/bad.py"
    assert failure.exception_type == "SyntaxError"
    assert failure.exception_class == "SyntaxError"
    assert failure.line == 1
    assert failure.reason_category == "syntax_incompatible"
    assert failure.exception_message


def test_syntax_error_is_distinguished_from_os_error(tmp_path: Path):
    syntax_path = tmp_path / "bad.py"
    syntax_path.write_text("def broken(:\n", encoding="utf-8")

    syntax_failure = diagnose_graph_parse_failure(syntax_path, "bad.py")
    missing_failure = diagnose_graph_parse_failure(tmp_path / "missing.py", "missing.py")

    assert syntax_failure is not None and syntax_failure.exception_type == "SyntaxError"
    assert missing_failure is not None and missing_failure.exception_type == "OSError"
    assert missing_failure.exception_class == "FileNotFoundError"
    assert missing_failure.reason_category == "missing_file"


def test_parse_failed_file_with_formal_candidates_is_detectable(tmp_path: Path):
    path = tmp_path / "src/bad.py"
    path.parent.mkdir(parents=True)
    path.write_text("def broken(:\n    pass\n", encoding="utf-8")
    chunk = CodeChunk(
        chunk_id="formal",
        file_path="src/bad.py",
        chunk_type="function",
        symbol="broken",
        start_line=1,
        end_line=2,
        text=path.read_text(encoding="utf-8"),
        metadata={},
    )
    index = RepoIndex(tmp_path, [chunk])
    graph = build_structure_graph(index)

    record = build_parse_failure_record(_instance(), index, graph, graph.parse_failures[0])

    assert record["formal_candidate_count"] == 1
    assert record["candidate_shape_impact"] == "FORMAL_STRUCTURE_LOSS"
    assert record["blocked"] is True
    assert "FORMAL_STRUCTURE_LOSS" in record["block_reasons"]


def test_import_forward_edges_are_justified_by_resolved_local_bindings(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {
            "src/a.py": "import pkg.helper as helper\n\ndef caller():\n    helper.target()\n",
            "pkg/helper.py": "def target():\n    pass\n",
        },
    )

    validation = validate_import_semantics(graph)

    assert validation.ok
    assert validation.forward_edge_count > 0
    assert validation.justified_forward_edge_count == validation.forward_edge_count


def test_unresolved_external_import_cannot_justify_import_edge(tmp_path: Path):
    graph = _graph(
        tmp_path,
        {"src/a.py": "import external.helper as helper\n\ndef caller():\n    helper.target()\n"},
    )
    caller = next(
        identity for identity, chunk in graph.nodes.items() if chunk.symbol == "caller"
    )
    applicable = applicable_resolved_import_modules(graph)

    assert applicable[caller] == frozenset()
    assert not graph.import_forward_edges
    assert validate_import_semantics(graph).ok


def test_import_reverse_is_exact_inverse_of_forward(tmp_path: Path):
    graph = _local_import_graph(tmp_path)

    assert graph.import_reverse_edges == frozenset(
        (target, source) for source, target in graph.import_forward_edges
    )
    assert validate_import_semantics(graph).ok


def test_import_adjacency_is_forward_reverse_union(tmp_path: Path):
    graph = _local_import_graph(tmp_path)

    assert set(graph.iter_edges("import_module")) == set(
        graph.import_forward_edges | graph.import_reverse_edges
    )
    assert validate_import_semantics(graph).ok


def test_diagnostics_do_not_change_graph_signature(tmp_path: Path):
    graph = _local_import_graph(tmp_path)
    before = graph_signature_sha256(graph)

    validate_import_semantics(graph)
    applicable_resolved_import_modules(graph)
    build_import_task_audit(_instance(), graph)

    assert graph_signature_sha256(graph) == before


def _local_import_graph(tmp_path: Path):
    return _graph(
        tmp_path,
        {
            "src/a.py": "from pkg.helper import target\n\ndef caller():\n    target()\n",
            "pkg/helper.py": "def target():\n    pass\n",
        },
    )


def _graph(tmp_path: Path, files: dict[str, str]):
    for relative, source in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return build_structure_graph(RepoIndex.build(tmp_path))


def _instance() -> DatasetInstance:
    return DatasetInstance(
        schema_version=SCHEMA_VERSION,
        instance_id="fixture-1",
        source="fixture",
        repo="owner/repo",
        base_commit="abcdef",
        query="diagnostic fixture",
    )
