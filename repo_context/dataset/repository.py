from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RepoPreparationResult:
    repo: str
    base_commit: str
    path: Path | None
    status: str
    reason: str = ""
    head: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def prepare_repository(
    repo: str,
    base_commit: str,
    cache_dir: str | Path = "data/cache/repos",
    remote_url: str | None = None,
    timeout: int = 300,
) -> RepoPreparationResult:
    repo = repo.strip()
    base_commit = base_commit.strip()
    if not repo:
        return RepoPreparationResult(repo, base_commit, None, "invalid_repo", "repo is empty")
    if not base_commit:
        return RepoPreparationResult(repo, base_commit, None, "invalid_base_commit", "base_commit is empty")

    root = Path(cache_dir).resolve()
    checkout = root / _repo_cache_name(repo)
    remote = remote_url or f"https://github.com/{repo}.git"
    root.mkdir(parents=True, exist_ok=True)

    if not (checkout / ".git").exists():
        clone = _git(["clone", "--filter=blob:none", remote, str(checkout)], cwd=None, timeout=timeout)
        if clone.returncode != 0:
            status = "clone_timeout" if clone.returncode == 124 else "clone_failed"
            return RepoPreparationResult(repo, base_commit, checkout, status, clone.stderr.strip())
    else:
        cached = _git(["rev-parse", f"{base_commit}^{{commit}}"], cwd=checkout, timeout=timeout)
        if cached.returncode != 0:
            fetch = _git(["fetch", "origin", base_commit], cwd=checkout, timeout=timeout)
            if fetch.returncode != 0:
                status = "fetch_timeout" if fetch.returncode == 124 else "fetch_failed"
                return RepoPreparationResult(repo, base_commit, checkout, status, fetch.stderr.strip())

    resolved = _git(["rev-parse", f"{base_commit}^{{commit}}"], cwd=checkout, timeout=timeout)
    if resolved.returncode != 0:
        fetch_commit = _git(["fetch", "origin", base_commit], cwd=checkout, timeout=timeout)
        if fetch_commit.returncode != 0:
            status = "fetch_timeout" if fetch_commit.returncode == 124 else "base_commit_not_found"
            return RepoPreparationResult(
                repo,
                base_commit,
                checkout,
                status,
                fetch_commit.stderr.strip() or resolved.stderr.strip(),
            )
        resolved = _git(["rev-parse", f"{base_commit}^{{commit}}"], cwd=checkout, timeout=timeout)
        if resolved.returncode != 0:
            return RepoPreparationResult(repo, base_commit, checkout, "base_commit_not_found", resolved.stderr.strip())

    resolved_commit = resolved.stdout.strip()
    checkout_result = _git(["checkout", "--force", resolved_commit], cwd=checkout, timeout=timeout)
    if checkout_result.returncode != 0:
        status = "checkout_timeout" if checkout_result.returncode == 124 else "checkout_failed"
        return RepoPreparationResult(repo, base_commit, checkout, status, checkout_result.stderr.strip())

    head_result = _git(["rev-parse", "HEAD"], cwd=checkout, timeout=timeout)
    if head_result.returncode != 0:
        return RepoPreparationResult(repo, base_commit, checkout, "head_validation_failed", head_result.stderr.strip())
    head = head_result.stdout.strip()
    if head != resolved_commit:
        return RepoPreparationResult(
            repo,
            base_commit,
            checkout,
            "head_mismatch",
            f"HEAD {head} != requested {resolved_commit}",
            head=head,
        )
    return RepoPreparationResult(repo, base_commit, checkout, "ok", head=head)


def ensure_repository_commit(
    repo: str,
    base_commit: str,
    cache_dir: str | Path = "data/cache/repos",
    remote_url: str | None = None,
    timeout: int = 300,
) -> RepoPreparationResult:
    repo = repo.strip()
    base_commit = base_commit.strip()
    if not repo:
        return RepoPreparationResult(repo, base_commit, None, "invalid_repo", "repo is empty")
    if not base_commit:
        return RepoPreparationResult(repo, base_commit, None, "invalid_base_commit", "base_commit is empty")

    root = Path(cache_dir).resolve()
    checkout = root / _repo_cache_name(repo)
    remote = remote_url or f"https://github.com/{repo}.git"
    root.mkdir(parents=True, exist_ok=True)

    if not (checkout / ".git").exists():
        clone = _git(["clone", "--filter=blob:none", "--no-checkout", remote, str(checkout)], cwd=None, timeout=timeout)
        if clone.returncode != 0:
            status = "clone_timeout" if clone.returncode == 124 else "clone_failed"
            return RepoPreparationResult(repo, base_commit, checkout, status, clone.stderr.strip())

    resolved = _git(["rev-parse", f"{base_commit}^{{commit}}"], cwd=checkout, timeout=timeout)
    if resolved.returncode != 0:
        fetch = _git(["fetch", "origin", base_commit], cwd=checkout, timeout=timeout)
        if fetch.returncode != 0:
            status = "fetch_timeout" if fetch.returncode == 124 else "base_commit_not_found"
            return RepoPreparationResult(repo, base_commit, checkout, status, fetch.stderr.strip() or resolved.stderr.strip())
        resolved = _git(["rev-parse", f"{base_commit}^{{commit}}"], cwd=checkout, timeout=timeout)
        if resolved.returncode != 0:
            return RepoPreparationResult(repo, base_commit, checkout, "base_commit_not_found", resolved.stderr.strip())

    return RepoPreparationResult(repo, base_commit, checkout, "ok", head=resolved.stdout.strip())


def read_file_at_commit(
    repo_path: str | Path,
    commit: str,
    repo_file_path: str,
    timeout: int = 300,
) -> bytes | None:
    result = _git_bytes(["show", f"{commit}:{repo_file_path}"], cwd=Path(repo_path), timeout=timeout)
    if result.returncode != 0:
        return None
    return result.stdout


def _repo_cache_name(repo: str) -> str:
    return repo.replace("/", "__").replace("\\", "__")


def _git(args: list[str], cwd: Path | None, timeout: int) -> subprocess.CompletedProcess[str]:
    command = ["git", *args]
    try:
        return subprocess.run(
            command,
            cwd=str(cwd) if cwd is not None else None,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(
            command,
            124,
            stdout=exc.stdout or "",
            stderr=f"git command timed out after {timeout}s: {' '.join(command)}",
        )


def _git_bytes(args: list[str], cwd: Path | None, timeout: int) -> subprocess.CompletedProcess[bytes]:
    command = ["git", *args]
    try:
        return subprocess.run(
            command,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(
            command,
            124,
            stdout=exc.stdout or b"",
            stderr=f"git command timed out after {timeout}s: {' '.join(command)}".encode("utf-8"),
        )
