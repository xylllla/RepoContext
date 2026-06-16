from __future__ import annotations

import ast
import hashlib
from pathlib import Path

from .schema import CodeChunk


def _line_slice(lines: list[str], start_line: int, end_line: int) -> str:
    return "".join(lines[start_line - 1 : end_line])


def _chunk_id(file_path: str, chunk_type: str, symbol: str, start: int, end: int) -> str:
    raw = f"{file_path}:{chunk_type}:{symbol}:{start}:{end}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _called_names(node: ast.AST) -> list[str]:
    names: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name):
                names.add(func.id)
            elif isinstance(func, ast.Attribute):
                names.add(func.attr)
        elif isinstance(child, ast.Name):
            names.add(child.id)
        elif isinstance(child, ast.Attribute):
            names.add(child.attr)
    return sorted(names)


def _imports(tree: ast.AST) -> list[str]:
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            imports.extend(f"{base}.{alias.name}" if base else alias.name for alias in node.names)
    return sorted(set(imports))


def chunk_python_file(path: Path, repo_root: Path) -> list[CodeChunk]:
    rel = path.relative_to(repo_root).as_posix()
    source = path.read_text(encoding="utf-8", errors="ignore")
    lines = source.splitlines(keepends=True)
    chunks: list[CodeChunk] = []

    try:
        tree = ast.parse(source)
    except SyntaxError:
        end_line = max(1, len(lines))
        return [
            CodeChunk(
                chunk_id=_chunk_id(rel, "file", "", 1, end_line),
                file_path=rel,
                chunk_type="file",
                symbol="",
                start_line=1,
                end_line=end_line,
                text=source,
                metadata={"parse_error": True},
            )
        ]

    file_imports = _imports(tree)
    import_nodes = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    if import_nodes:
        start = min(n.lineno for n in import_nodes)
        end = max(getattr(n, "end_lineno", n.lineno) for n in import_nodes)
        chunks.append(
            CodeChunk(
                chunk_id=_chunk_id(rel, "import_block", "imports", start, end),
                file_path=rel,
                chunk_type="import_block",
                symbol="imports",
                start_line=start,
                end_line=end,
                text=_line_slice(lines, start, end),
                metadata={"imports": file_imports, "calls": []},
            )
        )

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            start = node.lineno
            end = getattr(node, "end_lineno", node.lineno)
            chunks.append(
                CodeChunk(
                    chunk_id=_chunk_id(rel, "class", node.name, start, end),
                    file_path=rel,
                    chunk_type="class",
                    symbol=node.name,
                    start_line=start,
                    end_line=end,
                    text=_line_slice(lines, start, end),
                    metadata={
                        "imports": file_imports,
                        "calls": _called_names(node),
                        "methods": [m.name for m in node.body if isinstance(m, ast.FunctionDef)],
                    },
                )
            )
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    start = child.lineno
                    end = getattr(child, "end_lineno", child.lineno)
                    symbol = f"{node.name}.{child.name}"
                    chunks.append(
                        CodeChunk(
                            chunk_id=_chunk_id(rel, "method", symbol, start, end),
                            file_path=rel,
                            chunk_type="method",
                            symbol=symbol,
                            start_line=start,
                            end_line=end,
                            text=_line_slice(lines, start, end),
                            metadata={"imports": file_imports, "calls": _called_names(child), "parent": node.name},
                        )
                    )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = node.lineno
            end = getattr(node, "end_lineno", node.lineno)
            chunks.append(
                CodeChunk(
                    chunk_id=_chunk_id(rel, "function", node.name, start, end),
                    file_path=rel,
                    chunk_type="function",
                    symbol=node.name,
                    start_line=start,
                    end_line=end,
                    text=_line_slice(lines, start, end),
                    metadata={"imports": file_imports, "calls": _called_names(node)},
                )
            )

    if not chunks:
        end_line = max(1, len(lines))
        chunks.append(
            CodeChunk(
                chunk_id=_chunk_id(rel, "file", "", 1, end_line),
                file_path=rel,
                chunk_type="file",
                symbol="",
                start_line=1,
                end_line=end_line,
                text=source,
                metadata={"imports": file_imports, "calls": _called_names(tree)},
            )
        )
    return chunks
