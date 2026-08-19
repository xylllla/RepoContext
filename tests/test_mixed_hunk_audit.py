from __future__ import annotations

from pathlib import Path

from repo_context.dataset.gold import extract_edit_gold
from repo_context.dataset.mixed_hunk_audit import (
    HUMAN_DECISION_FIELDS,
    extract_declaration_evidence,
    _build_task_audit_record,
)
from repo_context.dataset.repository import RepoPreparationResult

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_REPO = Path(__file__).resolve().parent / "fixtures" / "patch_repo"


def test_mixed_hunk_audit_evidence_distinguishes_signature_changes_from_new_method():
    patch = _mixed_method_patch()
    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    evidence = extract_declaration_evidence(FIXTURE_REPO, patch, extraction)

    assert len(evidence) == 1
    added = evidence[0]["added_declarations"]
    added_by_name = {item["name"]: item for item in added}
    assert added_by_name["method"]["classified_as_new"] is False
    assert added_by_name["other"]["classified_as_new"] is False
    assert added_by_name["baz"]["classified_as_new"] is True
    assert added_by_name["baz"]["scope"] == "TailUser"
    assert added_by_name["baz"]["base_side_same_declaration"] == "absent"
    assert {symbol["symbol"] for symbol in evidence[0]["existing_base_symbols_mapped_from_old_lines"]} == {
        "TailUser.method",
        "TailUser.other",
    }


def test_mixed_hunk_audit_signature_only_change_has_no_new_declaration_evidence():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -10,2 +10,2 @@
-    def method(self):
+    def method(self) -> int:
         value = 1
"""
    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    evidence = extract_declaration_evidence(FIXTURE_REPO, patch, extraction)

    assert evidence == []


def test_mixed_hunk_audit_local_function_has_no_new_declaration_evidence():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -10,2 +10,5 @@
     def method(self):
-        value = 1
+        value = 2
+        def helper():
+            return value
+        helper()
"""
    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    evidence = extract_declaration_evidence(FIXTURE_REPO, patch, extraction)

    assert evidence == []


def test_mixed_hunk_audit_task_record_human_fields_stay_pending(monkeypatch):
    source_row = {
        "instance_id": "local__repo-mixed-audit",
        "repo": "local/repo",
        "base_commit": "abc123",
        "problem_statement": "Add baz without changing retrieval inputs",
        "patch": _mixed_method_patch(),
    }
    before_task = {
        "symbol_gold_status": "complete",
        "patch_metadata": {"no_base_symbol_edits": 0},
    }

    monkeypatch.setattr("repo_context.dataset.mixed_hunk_audit.ensure_repository_commit", _fake_prepare_fixture_repo)
    monkeypatch.setattr("repo_context.dataset.mixed_hunk_audit.read_file_at_commit", _fake_read_fixture_file)

    record = _build_task_audit_record(
        1,
        source_row,
        before_task,
        selected_120=True,
        dev30=False,
        cache_dir="unused",
        git_timeout=1,
        file_timeout=1,
    )

    assert record["selected_120"] is True
    assert record["dev30"] is False
    assert record["before"]["no_base_symbol_edits"] == 0
    assert record["after"]["no_base_symbol_edits"] == 1
    assert record["newly_detected_declaration_count"] == 1
    assert set(record["human"]) == set(HUMAN_DECISION_FIELDS)
    assert all(value == "pending" for key, value in record["human"].items() if key != "notes")
    assert record["human"]["notes"] == ""


def test_mixed_hunk_audit_module_does_not_import_retrieval_components():
    content = (ROOT / "repo_context" / "dataset" / "mixed_hunk_audit.py").read_text(encoding="utf-8")

    for forbidden in (
        "RandomRetriever",
        "PathRetriever",
        "BM25Retriever",
        "DenseRetriever",
        "HybridRetriever",
        "StructureAwareRetriever",
        "repo_context.retrievers",
        "repo_context.dense",
        "repo_context.hybrid",
        "evaluate_methods",
    ):
        assert forbidden not in content


def _mixed_method_patch() -> str:
    return (
        "diff --git a/tail_cases.py b/tail_cases.py\n"
        "--- a/tail_cases.py\n"
        "+++ b/tail_cases.py\n"
        "@@ -10,5 +10,8 @@\n"
        "-    def method(self):\n"
        "+    def method(self) -> int:\n"
        "         value = 1\n"
        " \n"
        "-    def other(self):\n"
        "+    def other(self) -> None:\n"
        "         pass\n"
        "+\n"
        "+    def baz(self):\n"
        "+        return None\n"
    )


def _fake_prepare_fixture_repo(repo, base_commit, cache_dir, remote_url=None, timeout=300):
    return RepoPreparationResult(repo, base_commit, FIXTURE_REPO, "ok", head=base_commit)


def _fake_read_fixture_file(repo_path, commit, repo_file_path, timeout=300):
    return FIXTURE_REPO.joinpath(*repo_file_path.split("/")).read_bytes()
