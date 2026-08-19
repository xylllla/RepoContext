from __future__ import annotations

import json
from pathlib import Path

import repo_context.dataset.local_declaration_audit as decrease_audit
from repo_context.dataset.repository import RepoPreparationResult

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_REPO = Path(__file__).resolve().parent / "fixtures" / "patch_repo"


def test_decrease_audit_reads_directional_decrease_ids_in_order():
    impact = {
        "directional_changes": {
            "patch_metadata.no_base_symbol_edits": {
                "decreased": ["task-b", "task-a"],
                "increased": [],
            }
        }
    }

    assert decrease_audit._decreased_no_base_ids(impact) == ["task-b", "task-a"]


def test_decrease_audit_record_shows_local_helper_owner_and_pending_human_fields(tmp_path, monkeypatch):
    instance_id = "local__repo-local-decrease"
    patch = (
        "diff --git a/tail_cases.py b/tail_cases.py\n"
        "--- a/tail_cases.py\n"
        "+++ b/tail_cases.py\n"
        "@@ -10,4 +10,7 @@\n"
        "     def method(self):\n"
        "         value = 1\n"
        "+        def helper():\n"
        "+            return value\n"
        "+        helper()\n"
        " \n"
        "     def other(self):\n"
    )
    impact_path = tmp_path / "impact.json"
    before_path = tmp_path / "before.json"
    selection_path = tmp_path / "selection.json"
    dev30_path = tmp_path / "dev30.jsonl"
    impact_path.write_text(
        json.dumps(
            {
                "directional_changes": {
                    "patch_metadata.no_base_symbol_edits": {
                        "decreased": [instance_id],
                        "increased": [],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    before_path.write_text(
        json.dumps(
            {
                "tasks": {
                    instance_id: {
                        "symbol_gold_status": "partial",
                        "patch_metadata": {"no_base_symbol_edits": 1},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    selection_path.write_text(json.dumps({"selected_tasks": [{"instance_id": instance_id}]}), encoding="utf-8")
    dev30_path.write_text(json.dumps({"instance_id": instance_id}) + "\n", encoding="utf-8")
    source_rows = [
        {
            "instance_id": instance_id,
            "repo": "local/repo",
            "base_commit": "abc123",
            "problem_statement": "Add local helper without changing retrieval inputs",
            "patch": patch,
        }
    ]

    monkeypatch.setattr(decrease_audit, "ensure_repository_commit", _fake_prepare_fixture_repo)
    monkeypatch.setattr(decrease_audit, "read_file_at_commit", _fake_read_fixture_file)

    audit = decrease_audit.build_local_declaration_decrease_audit(
        source_rows=source_rows,
        impact_path=impact_path,
        before_snapshot_path=before_path,
        selection_summary_path=selection_path,
        dev30_dataset_path=dev30_path,
        expected_decrease_count=None,
    )

    row = audit["rows"][0]
    declaration = row["declaration_evidence"][0]["added_declarations"][0]

    assert row["before"]["no_base_symbol_edits"] == 1
    assert row["after"]["no_base_symbol_edits"] == 0
    assert row["before"]["symbol_gold_status"] == "partial"
    assert row["after"]["symbol_gold_status"] == "complete"
    assert row["selected_120"] is True
    assert row["dev30"] is True
    assert declaration["name"] == "helper"
    assert declaration["classification_after_fix2"] == "local declaration"
    assert declaration["base_enclosing_formal_symbol"]["symbol"] == "TailUser.method"
    assert declaration["base_side_anchors"]["previous_anchor_is_owner_end"] is True
    assert declaration["base_side_anchors"]["added_indent_deeper_than_owner_header"] is True
    assert declaration["requires_human_review"] is False
    assert all(value == "pending" for key, value in row["human"].items() if key != "notes")
    assert row["human"]["notes"] == ""
    assert audit["summary"]["decreased_task_count"] == 1
    assert audit["summary"]["selected_120_count"] == 1
    assert audit["summary"]["dev30_count"] == 1


def test_decrease_audit_module_does_not_import_retrieval_components():
    content = (ROOT / "repo_context" / "dataset" / "local_declaration_audit.py").read_text(encoding="utf-8")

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


def _fake_prepare_fixture_repo(repo, base_commit, cache_dir, remote_url=None, timeout=300):
    return RepoPreparationResult(repo, base_commit, FIXTURE_REPO, "ok", head=base_commit)


def _fake_read_fixture_file(repo_path, commit, repo_file_path, timeout=300):
    return FIXTURE_REPO.joinpath(*repo_file_path.split("/")).read_bytes()
