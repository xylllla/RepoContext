from __future__ import annotations

from pathlib import Path

DEFAULT_EXCLUDES = {
    ".git",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    "dist",
    "build",
}
DEFAULT_EXTENSIONS = {".py"}


def iter_code_files(
    repo_root: str | Path,
    extensions: set[str] | None = None,
    excludes: set[str] | None = None,
) -> list[Path]:
    root = Path(repo_root).resolve()
    exts = extensions or DEFAULT_EXTENSIONS
    excluded = excludes or DEFAULT_EXCLUDES
    files: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in excluded for part in path.parts):
            continue
        if path.suffix in exts:
            files.append(path)
    return sorted(files)
