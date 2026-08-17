from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CodeChunk: #定义核心数据结构：可被检索的代码片段
    """A retrievable unit of repository context."""

    chunk_id: str
    file_path: str
    chunk_type: str  # file, import_block, class, function, method
    symbol: str
    start_line: int
    end_line: int
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def compact_header(self) -> str:
        location = f"{self.file_path}:{self.start_line}-{self.end_line}"
        symbol = self.symbol or "<file>"
        return f"[{self.chunk_type}] {symbol} @ {location}"

    @property
    def path_parts(self) -> list[str]:
        return [p for p in Path(self.file_path).parts if p]
