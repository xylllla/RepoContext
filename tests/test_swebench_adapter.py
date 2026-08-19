import shutil
import subprocess
from pathlib import Path

import pytest

from repo_context.dataset.swebench import (
    SwebenchAdapterError,
    build_pilot,
    convert_task_to_dataset_instance,
    detect_difficulty,
    parse_swebench_row,
    render_review_report,
    write_pilot_artifacts,
)
from repo_context.dataset.repository import RepoPreparationResult

FIXTURE_REPO = Path(__file__).resolve().parent / "fixtures" / "patch_repo"


def test_swebench_like_row_preserves_query_base_commit_and_patch():
    row = {
        "instance_id": "local__repo-1",
        "repo": "local/repo",
        "base_commit": "abc123",
        "problem_statement": " Fix standalone behavior \n\nDo not use patch text. ",
        "patch": _fixture_standalone_patch(),
        "test_patch": "diff --git a/tests/test_sample.py b/tests/test_sample.py\n",
        "version": "test-version",
    }

    task = parse_swebench_row(row)
    instance, _extraction = convert_task_to_dataset_instance(task, FIXTURE_REPO)

    assert task.field_names["problem_statement"] == "problem_statement"
    assert task.patch == row["patch"]
    assert task.test_patch == row["test_patch"]
    assert instance.base_commit == "abc123"
    assert instance.query == "Fix standalone behavior\n\nDo not use patch text."
    assert instance.problem_statement == row["problem_statement"]
    assert instance.issue_body is None
    assert {symbol.symbol for symbol in instance.gold_edit_symbols} == {"standalone"}
    assert instance.symbol_gold_status == "complete"
    assert instance.difficulty.explicit_file is False
    assert instance.difficulty.explicit_symbol is True


def test_swebench_row_requires_patch_and_problem_statement():
    with pytest.raises(SwebenchAdapterError) as exc:
        parse_swebench_row({"instance_id": "x", "repo": "local/repo", "base_commit": "abc123"})

    assert "missing required field" in str(exc.value)


def test_detect_difficulty_matches_file_and_symbol_evidence():
    difficulty, evidence = detect_difficulty(
        "The failure is in django.db.models.deletion and Collector.delete() handles it.",
        ["django/db/models/deletion.py", "django/db/models/query.py"],
        [
            _gold_symbol("django/db/models/deletion.py", "Collector.delete", "method"),
        ],
    )

    assert difficulty.explicit_file is True
    assert difficulty.explicit_symbol is True
    assert difficulty.multi_file is True
    assert evidence.explicit_file == ["django.db.models.deletion"]
    assert evidence.explicit_symbol == ["Collector.delete"]


def test_detect_difficulty_matches_file_path_inside_url():
    difficulty, evidence = detect_difficulty(
        "See https://github.com/fujiisoup/xarray/blob/main/xarray/core/variable.py#L641",
        ["xarray/core/variable.py"],
        [],
    )

    assert difficulty.explicit_file is True
    assert evidence.explicit_file == ["xarray/core/variable.py"]

    pytest_difficulty, pytest_evidence = detect_difficulty(
        "Regression around https://github.com/pytest-dev/pytest/blob/main/src/_pytest/logging.py#L699",
        ["src/_pytest/logging.py"],
        [],
    )

    assert pytest_difficulty.explicit_file is True
    assert pytest_evidence.explicit_file == ["src/_pytest/logging.py"]


def test_detect_difficulty_file_path_boundary_rejects_substring_false_positive():
    difficulty, evidence = detect_difficulty("The report mentions foobar.py only.", ["foo.py"], [])

    assert difficulty.explicit_file is False
    assert evidence.explicit_file == []


def test_build_pilot_records_invalid_row_filter_reason():
    result = build_pilot(
        [{"instance_id": "bad", "repo": "local/repo", "base_commit": "abc123"}],
        limit=1,
        cache_dir="unused",
    )

    assert result.attempted == 1
    assert len(result.accepted) == 0
    assert result.filtered[0].reason == "invalid_row"


def test_build_pilot_accounting_tracks_repo_cap_skips(monkeypatch):
    rows = [
        {
            "instance_id": f"local__repo-{index}",
            "repo": "local/repo",
            "base_commit": f"commit-{index}",
            "problem_statement": "Fix standalone behavior",
            "patch": _fixture_standalone_patch(),
        }
        for index in range(3)
    ]

    monkeypatch.setattr("repo_context.dataset.swebench.prepare_repository", _fake_prepare_fixture_repo)

    result = build_pilot(rows, limit=3, cache_dir="unused", max_tasks_per_repo=1)
    summary = result.summary_dict()

    assert summary["scanned"] == 3
    assert summary["processed"] == 1
    assert summary["accepted"] == 1
    assert summary["filtered"] == 0
    assert summary["skipped_repo_cap"] == 2
    assert summary["accounting_invariants"]["processed_equals_accepted_plus_filtered"] is True
    assert summary["accounting_invariants"]["scanned_equals_processed_plus_skipped_repo_cap"] is True
    assert result.attempted == result.processed


def test_build_pilot_filters_checkout_failure_and_continues(monkeypatch):
    rows = [
        {
            "instance_id": "local__repo-bad",
            "repo": "local/repo",
            "base_commit": "badcommit",
            "problem_statement": "Fix standalone behavior",
            "patch": _fixture_standalone_patch(),
        },
        {
            "instance_id": "local__repo-good",
            "repo": "local/repo",
            "base_commit": "goodcommit",
            "problem_statement": "Fix standalone behavior",
            "patch": _fixture_standalone_patch(),
        },
    ]

    def fake_prepare(repo, base_commit, cache_dir, remote_url=None, timeout=300):
        if base_commit == "badcommit":
            return RepoPreparationResult(repo, base_commit, FIXTURE_REPO, "checkout_timeout", "timeout while checking out")
        return RepoPreparationResult(repo, base_commit, FIXTURE_REPO, "ok", head=base_commit)

    monkeypatch.setattr("repo_context.dataset.swebench.prepare_repository", fake_prepare)

    result = build_pilot(rows, limit=1, cache_dir="unused")

    assert result.attempted == 2
    assert len(result.accepted) == 1
    assert result.accepted[0].task.instance_id == "local__repo-good"
    assert result.filtered[0].reason == "checkout_timeout"
    assert result.filtered[0].base_commit == "badcommit"


@pytest.mark.skipif(shutil.which("git") is None, reason="git executable is required")
def test_build_pilot_uses_local_checkout_and_gold_extraction(tmp_path):
    origin, commit = _make_git_repo(tmp_path)
    row = {
        "instance_id": "local__repo-2",
        "repo": "local/repo",
        "base_commit": commit,
        "problem_statement": "Fix standalone behavior",
        "patch": _standalone_patch(),
    }

    result = build_pilot(
        [row],
        limit=1,
        cache_dir=tmp_path / "cache",
        remote_url_overrides={"local/repo": str(origin)},
    )

    assert result.attempted == 1
    assert len(result.accepted) == 1
    instance = result.accepted[0].instance
    assert instance.repo == "local/repo"
    assert instance.base_commit == commit
    assert instance.gold_edit_files == ["sample.py"]
    assert {symbol.symbol for symbol in instance.gold_edit_symbols} == {"standalone"}


@pytest.mark.skipif(shutil.which("git") is None, reason="git executable is required")
def test_write_pilot_artifacts_from_local_build(tmp_path):
    origin, commit = _make_git_repo(tmp_path)
    row = {
        "instance_id": "local__repo-3",
        "repo": "local/repo",
        "base_commit": commit,
        "problem_statement": "Fix standalone behavior",
        "patch": _standalone_patch(),
    }
    result = build_pilot(
        [row],
        limit=1,
        cache_dir=tmp_path / "cache",
        remote_url_overrides={"local/repo": str(origin)},
    )

    artifacts = write_pilot_artifacts(result, tmp_path / "pilot" / "swebench_pilot.jsonl")

    assert artifacts["jsonl"].exists()
    assert artifacts["review"].exists()
    assert artifacts["checklist"].exists()
    assert artifacts["summary"].exists()
    assert "Manual Acceptance Table" in artifacts["review"].read_text(encoding="utf-8")
    assert '"query_ok": null' in artifacts["checklist"].read_text(encoding="utf-8")


def test_review_snippets_do_not_leak_between_same_repo_different_commits(tmp_path, monkeypatch):
    checkout = tmp_path / "shared_checkout"
    checkout.mkdir()
    rows = [
        {
            "instance_id": "local__repo-a",
            "repo": "local/repo",
            "base_commit": "commit-a",
            "problem_statement": "Fix standalone behavior",
            "patch": _standalone_marker_patch("version_a"),
        },
        {
            "instance_id": "local__repo-b",
            "repo": "local/repo",
            "base_commit": "commit-b",
            "problem_statement": "Fix standalone behavior",
            "patch": _standalone_marker_patch("version_b"),
        },
    ]

    def fake_prepare(repo, base_commit, cache_dir, remote_url=None, timeout=300):
        marker = "version_a" if base_commit == "commit-a" else "version_b"
        (checkout / "sample.py").write_text(
            "def standalone(value):\n"
            f"    marker = \"{marker}\"\n"
            "    return marker\n",
            encoding="utf-8",
        )
        return RepoPreparationResult(repo, base_commit, checkout, "ok", head=base_commit)

    monkeypatch.setattr("repo_context.dataset.swebench.prepare_repository", fake_prepare)

    result = build_pilot(rows, limit=2, cache_dir="unused")
    review = render_review_report(result)
    task_a_section = review.split("## Task 2:", 1)[0]
    task_b_section = review.split("## Task 2:", 1)[1]

    assert len(result.accepted) == 2
    assert '2:     marker = "version_a"' in task_a_section
    assert '2:     marker = "version_b"' not in task_a_section
    assert '2:     marker = "version_b"' in task_b_section


def test_review_evidence_for_pure_insertion_uses_extraction_trace(monkeypatch):
    row = {
        "instance_id": "local__repo-review-insertion",
        "repo": "local/repo",
        "base_commit": "abc123",
        "problem_statement": "Fix foo and bar",
        "patch": """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -2,1 +2,1 @@
-    a = 1
+    a = 2
@@ -5,2 +5,3 @@
 def bar():
     pass
+    value = 2
""",
    }
    monkeypatch.setattr("repo_context.dataset.swebench.prepare_repository", _fake_prepare_fixture_repo)

    result = build_pilot([row], limit=1, cache_dir="unused")
    review = render_review_report(result)
    insertion_block = _review_block_before_hunk(review, "@@ -5,2 +5,3 @@")

    assert "Mapped base symbol: bar" in insertion_block
    assert "foo" not in insertion_block


def test_review_evidence_for_new_method_insertion_reports_no_base_symbol(monkeypatch):
    row = {
        "instance_id": "local__repo-review-no-base",
        "repo": "local/repo",
        "base_commit": "abc123",
        "problem_statement": "Add method and update existing method",
        "patch": """diff --git a/adversarial.py b/adversarial.py
--- a/adversarial.py
+++ b/adversarial.py
@@ -14,5 +14,8 @@
 class User:
     def login(self):
         pass
 
+    def method(self):
+        return None
+
     role = "guest"
@@ -23,1 +26,1 @@
-        value = 1
+        value = 2
""",
    }
    monkeypatch.setattr("repo_context.dataset.swebench.prepare_repository", _fake_prepare_fixture_repo)

    result = build_pilot([row], limit=1, cache_dir="unused")
    review = render_review_report(result)
    insertion_block = _review_block_before_hunk(review, "@@ -14,5 +14,8 @@")
    modification_block = _review_block_before_hunk(review, "@@ -23,1 +26,1 @@")

    assert "Mapped base symbol: no_base_symbol" in insertion_block
    assert "Existing.method" not in insertion_block
    assert "Mapped base symbol: Existing.method" in modification_block


def test_review_evidence_for_mixed_hunk_reports_symbols_and_no_base(monkeypatch):
    row = {
        "instance_id": "local__repo-review-mixed-declaration",
        "repo": "local/repo",
        "base_commit": "abc123",
        "problem_statement": "Change method signatures and add copy",
        "patch": (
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
        ),
    }
    monkeypatch.setattr("repo_context.dataset.swebench.prepare_repository", _fake_prepare_fixture_repo)

    result = build_pilot([row], limit=1, cache_dir="unused")
    review = render_review_report(result)
    block = _review_block_before_hunk(review, "@@ -10,5 +10,8 @@")

    assert "TailUser.method" in block
    assert "TailUser.other" in block
    assert "no_base_symbol: inserted block declares symbol unavailable in base" in block


def test_review_evidence_for_normal_modification_stays_mapped(monkeypatch):
    row = {
        "instance_id": "local__repo-review-modification",
        "repo": "local/repo",
        "base_commit": "abc123",
        "problem_statement": "Fix standalone behavior",
        "patch": _fixture_standalone_patch(),
    }
    monkeypatch.setattr("repo_context.dataset.swebench.prepare_repository", _fake_prepare_fixture_repo)

    result = build_pilot([row], limit=1, cache_dir="unused")
    review = render_review_report(result)

    assert "Mapped base symbol: standalone" in review


def _standalone_patch() -> str:
    return """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -2,1 +2,1 @@
-    total = value + 1
+    total = value + 2
"""


def _standalone_marker_patch(marker: str) -> str:
    return f"""diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -2,1 +2,1 @@
-    marker = "{marker}"
+    marker = "changed"
"""


def _fixture_standalone_patch() -> str:
    return """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -5,1 +5,1 @@
-    total = value + 1
+    total = value + 2
"""


def _make_git_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "origin"
    repo.mkdir()
    _git(["init"], repo)
    _git(["config", "user.email", "test@example.com"], repo)
    _git(["config", "user.name", "RepoContext Test"], repo)
    (repo / "sample.py").write_text(
        "def standalone(value):\n"
        "    total = value + 1\n"
        "    return total\n",
        encoding="utf-8",
    )
    _git(["add", "sample.py"], repo)
    _git(["commit", "-m", "initial"], repo)
    commit = _git(["rev-parse", "HEAD"], repo).stdout.strip()
    return repo, commit


def _gold_symbol(file: str, symbol: str, symbol_type: str):
    from repo_context.dataset.schema import GoldSymbol

    return GoldSymbol(file=file, symbol=symbol, symbol_type=symbol_type, start_line=1, end_line=3)


def _fake_prepare_fixture_repo(repo, base_commit, cache_dir, remote_url=None, timeout=300):
    return RepoPreparationResult(repo, base_commit, FIXTURE_REPO, "ok", head=base_commit)


def _review_block_before_hunk(review: str, hunk_header: str) -> str:
    index = review.index(hunk_header)
    start = review.rfind("####", 0, index)
    return review[start:index]


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
    return result
