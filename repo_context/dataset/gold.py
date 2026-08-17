from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from repo_context.chunker import chunk_python_file
from repo_context.schema import CodeChunk

from .patch import DiffHunk, parse_unified_diff
from .schema import (
    ChangedFile,
    GOLD_SYMBOL_TYPES,
    GoldSymbol,
    PatchMetadata,
    dedupe_paths,
    dedupe_symbols,
    infer_language,
    normalize_repo_path,
)


@dataclass(frozen=True)
class UnresolvedHunk:
    file_path: str
    old_start: int
    old_count: int
    reason: str


@dataclass(frozen=True)
class NoBaseSymbolEdit:
    file_path: str
    old_start: int
    old_count: int
    reason: str


@dataclass(frozen=True)
class HunkMappingEvidence:
    file_path: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    old_touched_lines: list[int] = field(default_factory=list)
    mapped_symbols: list[GoldSymbol] = field(default_factory=list)
    no_base_reasons: list[str] = field(default_factory=list)
    symbol_unavailable_edits: int = 0
    unresolved_reason: str | None = None


@dataclass(frozen=True)
class PatchGoldExtraction:
    changed_files: list[ChangedFile]
    gold_edit_files: list[str]
    gold_test_files: list[str]
    gold_edit_symbols: list[GoldSymbol]
    symbol_gold_status: str
    patch_metadata: PatchMetadata
    unresolved_hunks: list[UnresolvedHunk] = field(default_factory=list)
    no_base_symbol_edits: list[NoBaseSymbolEdit] = field(default_factory=list)
    hunk_evidence: list[HunkMappingEvidence] = field(default_factory=list)


@dataclass(frozen=True)
class InsertionBlock:
    added_lines: list[str]
    previous_old_line: int | None
    next_old_line: int | None

    @property
    def boundary(self) -> float | None:
        if self.previous_old_line is not None:
            return self.previous_old_line + 0.5
        if self.next_old_line is not None:
            return self.next_old_line - 0.5
        return None


@dataclass(frozen=True)
class HunkMapping:
    symbols: list[GoldSymbol] = field(default_factory=list)
    no_base_reasons: list[str] = field(default_factory=list)
    symbol_unavailable_edits: int = 0
    unresolved_reason: str | None = None


def extract_edit_gold(repo_root: str | Path, patch_text: str) -> PatchGoldExtraction:
    root = Path(repo_root).resolve()
    file_diffs = parse_unified_diff(patch_text)
    changed_files = [file_diff.to_changed_file() for file_diff in file_diffs]
    gold_edit_files: list[str] = []
    gold_test_files: list[str] = []
    gold_edit_symbols: list[GoldSymbol] = []
    unresolved: list[UnresolvedHunk] = []
    no_base_symbol_edits: list[NoBaseSymbolEdit] = []
    hunk_evidence: list[HunkMappingEvidence] = []
    symbol_unavailable_edits = 0

    for file_diff, changed in zip(file_diffs, changed_files):
        if changed.is_test_file:
            gold_test_files.append(changed.display_path)
            continue

        if changed.change_type == "added":
            for hunk in file_diff.hunks:
                no_base_symbol_edits.append(_no_base_symbol(hunk, "added file unavailable in base"))
                hunk_evidence.append(
                    _hunk_evidence(hunk, HunkMapping(no_base_reasons=["added file unavailable in base"]))
                )
            continue

        base_path = changed.base_path
        if not base_path:
            for hunk in file_diff.hunks:
                unresolved.append(_unresolved(hunk, "missing base path"))
                hunk_evidence.append(_hunk_evidence(hunk, HunkMapping(unresolved_reason="missing base path")))
            continue

        if infer_language(base_path) != "python":
            for hunk in file_diff.hunks:
                unresolved.append(_unresolved(hunk, "unsupported symbol language"))
                hunk_evidence.append(_hunk_evidence(hunk, HunkMapping(unresolved_reason="unsupported symbol language")))
            continue

        base_file = _repo_file(root, base_path)
        if not base_file.exists():
            for hunk in file_diff.hunks:
                unresolved.append(_unresolved(hunk, "base file not found"))
                hunk_evidence.append(_hunk_evidence(hunk, HunkMapping(unresolved_reason="base file not found")))
            continue

        gold_edit_files.append(base_path)
        chunks = _load_base_chunks(base_file, root)
        for hunk in file_diff.hunks:
            mapping = _map_hunk_to_symbols(hunk, chunks)
            hunk_evidence.append(_hunk_evidence(hunk, mapping))
            gold_edit_symbols.extend(mapping.symbols)
            symbol_unavailable_edits += mapping.symbol_unavailable_edits
            for reason in mapping.no_base_reasons:
                no_base_symbol_edits.append(_no_base_symbol(hunk, reason))
            if mapping.unresolved_reason is not None:
                unresolved.append(_unresolved(hunk, mapping.unresolved_reason))

    gold_edit_symbols = dedupe_symbols(gold_edit_symbols)
    unresolved_reasons = [item.reason for item in unresolved]
    missing_symbol_edits = len(unresolved) + len(no_base_symbol_edits) + symbol_unavailable_edits
    symbol_gold_status = _symbol_gold_status(gold_edit_symbols, missing_symbol_edits)
    metadata = PatchMetadata(
        has_new_files=any(item.change_type == "added" for item in changed_files),
        has_deleted_files=any(item.change_type == "deleted" for item in changed_files),
        has_renames=any(item.change_type == "renamed" for item in changed_files),
        unresolved_hunks=len(unresolved),
        unresolved_symbols=len(unresolved),
        no_base_symbol_edits=len(no_base_symbol_edits),
        symbol_unavailable_edits=symbol_unavailable_edits,
        unresolved_reasons=unresolved_reasons,
    )
    return PatchGoldExtraction(
        changed_files=changed_files,
        gold_edit_files=dedupe_paths(gold_edit_files),
        gold_test_files=dedupe_paths(gold_test_files),
        gold_edit_symbols=gold_edit_symbols,
        symbol_gold_status=symbol_gold_status,
        patch_metadata=metadata,
        unresolved_hunks=unresolved,
        no_base_symbol_edits=no_base_symbol_edits,
        hunk_evidence=hunk_evidence,
    )


def _repo_file(repo_root: Path, repo_path: str) -> Path:
    return repo_root.joinpath(*normalize_repo_path(repo_path).split("/"))


def _load_base_chunks(base_file: Path, repo_root: Path) -> list[CodeChunk]:
    return chunk_python_file(base_file, repo_root)


def _map_hunk_to_symbols(hunk: DiffHunk, chunks: list[CodeChunk]) -> HunkMapping:
    touched_lines = hunk.old_touched_lines()
    if touched_lines:
        return _symbols_for_lines(touched_lines, chunks)
    if hunk.is_pure_insertion():
        return _symbols_for_insertion(hunk, chunks)
    return HunkMapping(unresolved_reason="no reliable base symbol mapping")


def _symbols_for_lines(lines: list[int], chunks: list[CodeChunk]) -> HunkMapping:
    symbols: list[GoldSymbol] = []
    unavailable_keys: set[tuple[str, str, int, int] | tuple[str]] = set()
    for line in sorted(set(lines)):
        owner = _owner_for_line(line, chunks)
        if owner is None:
            unavailable_keys.add(("module",))
        elif _is_gold_symbol_chunk(owner):
            symbols.append(_chunk_to_symbol(owner))
        else:
            unavailable_keys.add((owner.file_path, owner.chunk_type, owner.start_line, owner.end_line))
    return HunkMapping(
        symbols=dedupe_symbols(symbols),
        symbol_unavailable_edits=len(unavailable_keys),
    )


def _symbols_for_insertion(hunk: DiffHunk, chunks: list[CodeChunk]) -> HunkMapping:
    symbols: list[GoldSymbol] = []
    no_base_reasons: list[str] = []
    symbol_unavailable_edits = 0
    unresolved_reason: str | None = None

    for block in _insertion_blocks(hunk):
        if _added_block_declares_new_symbol(block.added_lines):
            no_base_reasons.append("inserted block declares symbol unavailable in base")
            continue
        tail_owner = _owner_for_tail_insertion(block, chunks)
        if tail_owner is not None:
            symbols.append(_chunk_to_symbol(tail_owner))
            continue
        boundary = block.boundary
        if boundary is None:
            unresolved_reason = "pure insertion has no reliable base-side boundary"
            continue
        owner = _owner_for_boundary(boundary, chunks)
        if owner is None:
            symbol_unavailable_edits += 1
            continue
        symbols.append(_chunk_to_symbol(owner))

    return HunkMapping(
        symbols=dedupe_symbols(symbols),
        no_base_reasons=no_base_reasons,
        symbol_unavailable_edits=symbol_unavailable_edits,
        unresolved_reason=unresolved_reason,
    )


def _insertion_blocks(hunk: DiffHunk) -> list[InsertionBlock]:
    blocks: list[InsertionBlock] = []
    index = 0
    while index < len(hunk.lines):
        if hunk.lines[index].kind != "add":
            index += 1
            continue
        start = index
        added_lines: list[str] = []
        while index < len(hunk.lines) and hunk.lines[index].kind == "add":
            added_lines.append(hunk.lines[index].text)
            index += 1
        previous_old = _nearest_old_line_before(hunk, start)
        next_old = _nearest_old_line_after(hunk, index)
        if previous_old is None and next_old is None and hunk.old_count == 0:
            previous_old = max(0, hunk.old_start)
        blocks.append(InsertionBlock(added_lines, previous_old, next_old))
    return blocks


def _nearest_old_line_before(hunk: DiffHunk, index: int) -> int | None:
    for line in reversed(hunk.lines[:index]):
        if line.old_line is not None:
            return line.old_line
    return None


def _nearest_old_line_after(hunk: DiffHunk, index: int) -> int | None:
    for line in hunk.lines[index:]:
        if line.old_line is not None:
            return line.old_line
    return None


def _added_block_declares_new_symbol(added_lines: list[str]) -> bool:
    for line in added_lines:
        stripped = line.strip()
        if stripped.startswith(("def ", "class ", "async def ")):
            return True
    return False


def _owner_for_tail_insertion(block: InsertionBlock, chunks: list[CodeChunk]) -> CodeChunk | None:
    if block.previous_old_line is None:
        return None
    previous_owner = _owner_for_line(block.previous_old_line, chunks)
    if previous_owner is None or not _is_gold_symbol_chunk(previous_owner):
        return None
    if block.previous_old_line != previous_owner.end_line:
        return None
    added_indent = _min_nonblank_indent(block.added_lines)
    if added_indent is None:
        return None
    if added_indent <= _chunk_header_indent(previous_owner):
        return None
    return previous_owner


def _min_nonblank_indent(lines: list[str]) -> int | None:
    indents = [_indent_width(line) for line in lines if line.strip()]
    if not indents:
        return None
    return min(indents)


def _chunk_header_indent(chunk: CodeChunk) -> int:
    first_line = chunk.text.splitlines()[0] if chunk.text.splitlines() else ""
    return _indent_width(first_line)


def _indent_width(line: str) -> int:
    width = 0
    for char in line:
        if char == " ":
            width += 1
        elif char == "\t":
            width += 4
        else:
            break
    return width


def _owner_for_line(line: int, chunks: list[CodeChunk]) -> CodeChunk | None:
    containing = [chunk for chunk in chunks if chunk.start_line <= line <= chunk.end_line]
    methods = [chunk for chunk in containing if chunk.chunk_type in {"method", "function"}]
    if methods:
        return _smallest(methods)
    classes = [chunk for chunk in containing if chunk.chunk_type == "class"]
    if classes:
        return _smallest(classes)
    imports = [chunk for chunk in containing if chunk.chunk_type == "import_block"]
    if imports:
        return _smallest(imports)
    return None


def _owner_for_boundary(boundary: float, chunks: list[CodeChunk]) -> CodeChunk | None:
    containing = [
        chunk
        for chunk in chunks
        if _is_gold_symbol_chunk(chunk) and chunk.start_line < boundary < chunk.end_line
    ]
    methods = [chunk for chunk in containing if chunk.chunk_type in {"method", "function"}]
    if methods:
        return _smallest(methods)
    classes = [chunk for chunk in containing if chunk.chunk_type == "class"]
    if classes:
        return _smallest(classes)
    return None


def _smallest(chunks: list[CodeChunk]) -> CodeChunk:
    return min(chunks, key=lambda chunk: (chunk.end_line - chunk.start_line, chunk.start_line))


def _chunk_to_symbol(chunk: CodeChunk) -> GoldSymbol:
    if not _is_gold_symbol_chunk(chunk):
        raise ValueError(f"Cannot create gold symbol for chunk_type={chunk.chunk_type}")
    return GoldSymbol(
        file=chunk.file_path,
        symbol=chunk.symbol,
        symbol_type=chunk.chunk_type,
        start_line=chunk.start_line,
        end_line=chunk.end_line,
    )


def _is_gold_symbol_chunk(chunk: CodeChunk) -> bool:
    return chunk.chunk_type in GOLD_SYMBOL_TYPES


def _symbol_gold_status(symbols: list[GoldSymbol], missing_symbol_edits: int) -> str:
    if symbols and missing_symbol_edits == 0:
        return "complete"
    if symbols:
        return "partial"
    return "unavailable"


def _unresolved(hunk: DiffHunk, reason: str) -> UnresolvedHunk:
    return UnresolvedHunk(
        file_path=hunk.file_path,
        old_start=hunk.old_start,
        old_count=hunk.old_count,
        reason=reason,
    )


def _no_base_symbol(hunk: DiffHunk, reason: str) -> NoBaseSymbolEdit:
    return NoBaseSymbolEdit(
        file_path=hunk.file_path,
        old_start=hunk.old_start,
        old_count=hunk.old_count,
        reason=reason,
    )


def _hunk_evidence(hunk: DiffHunk, mapping: HunkMapping) -> HunkMappingEvidence:
    return HunkMappingEvidence(
        file_path=hunk.file_path,
        old_start=hunk.old_start,
        old_count=hunk.old_count,
        new_start=hunk.new_start,
        new_count=hunk.new_count,
        old_touched_lines=hunk.old_touched_lines(),
        mapped_symbols=dedupe_symbols(mapping.symbols),
        no_base_reasons=list(mapping.no_base_reasons),
        symbol_unavailable_edits=mapping.symbol_unavailable_edits,
        unresolved_reason=mapping.unresolved_reason,
    )
