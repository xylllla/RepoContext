from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .schema import ChangedFile, is_test_path, normalize_repo_path

HUNK_RE = re.compile(
    r"^@@ -(?P<old_start>\d+)(?:,(?P<old_count>\d+))? "
    r"\+(?P<new_start>\d+)(?:,(?P<new_count>\d+))? @@(?P<header>.*)$"
)


class DiffParseError(ValueError):
    """Raised when a unified diff cannot be parsed conservatively."""


@dataclass(frozen=True)
class HunkLine:
    kind: str
    old_line: int | None
    new_line: int | None
    text: str


@dataclass
class DiffHunk:
    file_path: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    section_header: str = ""
    lines: list[HunkLine] = field(default_factory=list)

    def old_touched_lines(self) -> list[int]:
        return [line.old_line for line in self.lines if line.kind == "delete" and line.old_line is not None]

    def old_context_lines(self) -> list[int]:
        return [line.old_line for line in self.lines if line.kind == "context" and line.old_line is not None]

    def has_additions(self) -> bool:
        return any(line.kind == "add" for line in self.lines)

    def is_pure_insertion(self) -> bool:
        return self.has_additions() and not self.old_touched_lines()

    def touched_old_ranges(self) -> list[tuple[int, int]]:
        lines = sorted(set(self.old_touched_lines()))
        if not lines:
            return []
        ranges: list[tuple[int, int]] = []
        start = prev = lines[0]
        for line in lines[1:]:
            if line == prev + 1:
                prev = line
                continue
            ranges.append((start, prev))
            start = prev = line
        ranges.append((start, prev))
        return ranges


@dataclass
class FileDiff:
    old_path: str | None
    new_path: str | None
    change_type: str = "modified"
    hunks: list[DiffHunk] = field(default_factory=list)
    is_new_file: bool = False
    is_deleted_file: bool = False
    is_rename: bool = False

    @property
    def base_path(self) -> str:
        return self.old_path or ""

    @property
    def display_path(self) -> str:
        return self.new_path or self.old_path or ""

    def finalize(self) -> None:
        if self.is_new_file or self.old_path is None:
            self.change_type = "added"
        elif self.is_deleted_file or self.new_path is None:
            self.change_type = "deleted"
        elif self.is_rename:
            self.change_type = "renamed"
        else:
            self.change_type = "modified"
        hunk_path = self.base_path or self.display_path
        for hunk in self.hunks:
            hunk.file_path = hunk_path

    def to_changed_file(self) -> ChangedFile:
        self.finalize()
        return ChangedFile(
            old_path=self.old_path,
            new_path=self.new_path,
            change_type=self.change_type,
            is_test_file=is_test_path(self.display_path),
            available_in_base=self.change_type != "added",
        )


def parse_unified_diff(patch_text: str) -> list[FileDiff]:
    file_diffs: list[FileDiff] = []
    current: FileDiff | None = None
    current_hunk: DiffHunk | None = None
    old_line = 0
    new_line = 0

    def finish_current() -> None:
        if current is not None:
            current.finalize()
            file_diffs.append(current)

    for raw_line in patch_text.splitlines():
        if raw_line.startswith("diff --git "):
            finish_current()
            current = _parse_diff_git_line(raw_line)
            current_hunk = None
            continue

        if current is None:
            if raw_line.startswith("@@"):
                raise DiffParseError(f"Hunk header appeared before file header: {raw_line}")
            continue

        if raw_line.startswith("new file mode"):
            current.is_new_file = True
            continue
        if raw_line.startswith("deleted file mode"):
            current.is_deleted_file = True
            continue
        if raw_line.startswith("rename from "):
            current.old_path = normalize_repo_path(raw_line[len("rename from ") :])
            current.is_rename = True
            continue
        if raw_line.startswith("rename to "):
            current.new_path = normalize_repo_path(raw_line[len("rename to ") :])
            current.is_rename = True
            continue
        if raw_line.startswith("--- "):
            current.old_path = _parse_file_marker(raw_line[4:])
            if current.old_path is None:
                current.is_new_file = True
            continue
        if raw_line.startswith("+++ "):
            current.new_path = _parse_file_marker(raw_line[4:])
            if current.new_path is None:
                current.is_deleted_file = True
            continue
        if raw_line.startswith("@@"):
            current_hunk = _parse_hunk_header(raw_line, current.base_path or current.display_path)
            current.hunks.append(current_hunk)
            old_line = current_hunk.old_start
            new_line = current_hunk.new_start
            continue

        if current_hunk is not None:
            parsed, old_line, new_line = _parse_hunk_line(raw_line, old_line, new_line)
            if parsed is not None:
                current_hunk.lines.append(parsed)

    finish_current()
    if not file_diffs and patch_text.strip():
        raise DiffParseError("No file diffs found in patch")
    return file_diffs


def changed_files_from_patch(patch_text: str) -> list[ChangedFile]:
    return [file_diff.to_changed_file() for file_diff in parse_unified_diff(patch_text)]


def _parse_diff_git_line(line: str) -> FileDiff:
    parts = line.split()
    if len(parts) < 4:
        raise DiffParseError(f"Malformed diff --git line: {line}")
    return FileDiff(old_path=_strip_prefixed_path(parts[2]), new_path=_strip_prefixed_path(parts[3]))


def _parse_file_marker(value: str) -> str | None:
    path = value.split("\t", 1)[0].strip()
    if path == "/dev/null":
        return None
    return _strip_prefixed_path(path)


def _strip_prefixed_path(path: str) -> str:
    return normalize_repo_path(path.strip().strip('"'))


def _parse_hunk_header(line: str, file_path: str) -> DiffHunk:
    match = HUNK_RE.match(line)
    if not match:
        raise DiffParseError(f"Malformed hunk header: {line}")
    return DiffHunk(
        file_path=file_path,
        old_start=int(match.group("old_start")),
        old_count=int(match.group("old_count") or 1),
        new_start=int(match.group("new_start")),
        new_count=int(match.group("new_count") or 1),
        section_header=match.group("header").strip(),
    )


def _parse_hunk_line(line: str, old_line: int, new_line: int) -> tuple[HunkLine | None, int, int]:
    if line.startswith("\\"):
        return None, old_line, new_line
    if not line:
        raise DiffParseError("Malformed empty hunk line")
    prefix = line[0]
    text = line[1:]
    if prefix == " ":
        return HunkLine("context", old_line, new_line, text), old_line + 1, new_line + 1
    if prefix == "-":
        return HunkLine("delete", old_line, None, text), old_line + 1, new_line
    if prefix == "+":
        return HunkLine("add", None, new_line, text), old_line, new_line + 1
    raise DiffParseError(f"Malformed hunk line: {line}")
