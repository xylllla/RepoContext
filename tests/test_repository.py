import shutil
import subprocess
from pathlib import Path

import pytest

from repo_context.dataset.repository import prepare_repository


pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git executable is required")


def test_prepare_repository_clones_checks_out_and_validates_head(tmp_path):
    origin, commit = _make_git_repo(tmp_path)

    result = prepare_repository(
        "local/repo",
        commit,
        cache_dir=tmp_path / "cache",
        remote_url=str(origin),
    )

    assert result.ok
    assert result.path is not None
    assert result.head == commit
    assert (result.path / "sample.py").exists()


def test_prepare_repository_reports_missing_base_commit(tmp_path):
    origin, _commit = _make_git_repo(tmp_path)

    result = prepare_repository(
        "local/repo",
        "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
        cache_dir=tmp_path / "cache",
        remote_url=str(origin),
    )

    assert result.status == "base_commit_not_found"
    assert not result.ok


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


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
    return result
