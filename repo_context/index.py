from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .chunker import chunk_python_file
from .scanner import iter_code_files
from .schema import CodeChunk


@dataclass
class RepoIndex:
    repo_root: Path
    chunks: list[CodeChunk]

    @classmethod
    def build(cls, repo_root: str | Path) -> "RepoIndex":
        root = Path(repo_root).resolve()
        chunks: list[CodeChunk] = []
        for file in iter_code_files(root):
            if file.suffix == ".py":
                chunks.extend(chunk_python_file(file, root))
        return cls(repo_root=root, chunks=chunks)

    def __len__(self) -> int:
        return len(self.chunks)
