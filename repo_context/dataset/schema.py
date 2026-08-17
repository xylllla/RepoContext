from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "0.2"
SUPPORTED_SCHEMA_VERSIONS = {"0.1", "0.2"}

CHANGE_TYPES = {"modified", "added", "deleted", "renamed"}
SYMBOL_GOLD_STATUSES = {"complete", "partial", "unavailable"}
GOLD_SYMBOL_TYPES = {"function", "method", "class"}


def normalize_repo_path(path: str | Path | None) -> str:
    if path is None:
        return ""
    raw = str(path).replace("\\", "/").strip()
    if not raw:
        return ""
    if raw == "/dev/null":
        return raw
    if raw.startswith("a/") or raw.startswith("b/"):
        raw = raw[2:]
    while raw.startswith("./"):
        raw = raw[2:]
    parts: list[str] = []
    for part in raw.split("/"):
        if not part or part == ".":
            continue
        if part == "..":
            raise ValueError(f"Repository paths cannot contain '..': {path}")
        parts.append(part)
    return "/".join(parts)


def dedupe_paths(paths: list[str | Path]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []
    for path in paths:
        value = normalize_repo_path(path)
        if value and value not in seen:
            seen.add(value)
            normalized.append(value)
    return normalized


def is_test_path(path: str | Path | None) -> bool:
    normalized = normalize_repo_path(path).lower()
    if not normalized:
        return False
    parts = normalized.split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") or name.endswith("_test.py")


def infer_language(path: str | Path | None) -> str | None:
    normalized = normalize_repo_path(path)
    if normalized.endswith(".py"):
        return "python"
    return None


@dataclass(frozen=True)
class GoldSymbol:
    file: str
    symbol: str
    symbol_type: str
    start_line: int
    end_line: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "file", normalize_repo_path(self.file))
        if not self.file:
            raise ValueError("GoldSymbol.file is required")
        if not self.symbol_type:
            raise ValueError("GoldSymbol.symbol_type is required")
        if self.start_line < 1:
            raise ValueError("GoldSymbol.start_line must be >= 1")
        if self.end_line < self.start_line:
            raise ValueError("GoldSymbol.end_line must be >= start_line")

    def key(self) -> tuple[str, str, str, int, int]:
        return (self.file, self.symbol, self.symbol_type, self.start_line, self.end_line)

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "symbol": self.symbol,
            "symbol_type": self.symbol_type,
            "start_line": self.start_line,
            "end_line": self.end_line,
        }

    @classmethod
    def from_dict(cls, item: dict[str, Any]) -> "GoldSymbol":
        return cls(
            file=item["file"],
            symbol=item.get("symbol", ""),
            symbol_type=item["symbol_type"],
            start_line=int(item["start_line"]),
            end_line=int(item["end_line"]),
        )


def dedupe_symbols(symbols: list[GoldSymbol]) -> list[GoldSymbol]:
    seen: set[tuple[str, str, str, int, int]] = set()
    result: list[GoldSymbol] = []
    for symbol in symbols:
        key = symbol.key()
        if key not in seen:
            seen.add(key)
            result.append(symbol)
    return result


@dataclass(frozen=True)
class ChangedFile:
    old_path: str | None
    new_path: str | None
    change_type: str
    is_test_file: bool | None = None
    available_in_base: bool | None = None
    language: str | None = None

    def __post_init__(self) -> None:
        old_path = normalize_repo_path(self.old_path) or None
        new_path = normalize_repo_path(self.new_path) or None
        object.__setattr__(self, "old_path", old_path)
        object.__setattr__(self, "new_path", new_path)
        if self.change_type not in CHANGE_TYPES:
            raise ValueError(f"Unsupported change_type: {self.change_type}")
        if old_path is None and new_path is None:
            raise ValueError("ChangedFile requires old_path or new_path")
        if self.is_test_file is None:
            object.__setattr__(self, "is_test_file", is_test_path(new_path or old_path))
        if self.available_in_base is None:
            object.__setattr__(self, "available_in_base", self.change_type != "added")
        if self.language is None:
            object.__setattr__(self, "language", infer_language(old_path or new_path))

    @property
    def base_path(self) -> str:
        return self.old_path or ""

    @property
    def display_path(self) -> str:
        return self.new_path or self.old_path or ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "old_path": self.old_path,
            "new_path": self.new_path,
            "change_type": self.change_type,
            "is_test_file": self.is_test_file,
            "available_in_base": self.available_in_base,
            "language": self.language,
        }

    @classmethod
    def from_dict(cls, item: dict[str, Any]) -> "ChangedFile":
        return cls(
            old_path=item.get("old_path"),
            new_path=item.get("new_path"),
            change_type=item["change_type"],
            is_test_file=item.get("is_test_file"),
            available_in_base=item.get("available_in_base"),
            language=item.get("language"),
        )


@dataclass(frozen=True)
class DifficultyMetadata:
    explicit_file: bool = False
    explicit_symbol: bool = False
    multi_file: bool = False
    level: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "explicit_file": self.explicit_file,
            "explicit_symbol": self.explicit_symbol,
            "multi_file": self.multi_file,
            "level": self.level,
        }

    @classmethod
    def from_dict(cls, item: dict[str, Any] | None) -> "DifficultyMetadata":
        item = item or {}
        return cls(
            explicit_file=bool(item.get("explicit_file", False)),
            explicit_symbol=bool(item.get("explicit_symbol", False)),
            multi_file=bool(item.get("multi_file", False)),
            level=item.get("level"),
        )


@dataclass(frozen=True)
class PatchMetadata:
    has_new_files: bool = False
    has_deleted_files: bool = False
    has_renames: bool = False
    unresolved_hunks: int = 0
    unresolved_symbols: int = 0
    no_base_symbol_edits: int = 0
    symbol_unavailable_edits: int = 0
    unresolved_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "has_new_files": self.has_new_files,
            "has_deleted_files": self.has_deleted_files,
            "has_renames": self.has_renames,
            "unresolved_hunks": self.unresolved_hunks,
            "unresolved_symbols": self.unresolved_symbols,
            "no_base_symbol_edits": self.no_base_symbol_edits,
            "symbol_unavailable_edits": self.symbol_unavailable_edits,
            "unresolved_reasons": list(self.unresolved_reasons),
        }

    @classmethod
    def from_dict(cls, item: dict[str, Any] | None) -> "PatchMetadata":
        item = item or {}
        return cls(
            has_new_files=bool(item.get("has_new_files", False)),
            has_deleted_files=bool(item.get("has_deleted_files", False)),
            has_renames=bool(item.get("has_renames", False)),
            unresolved_hunks=int(item.get("unresolved_hunks", 0)),
            unresolved_symbols=int(item.get("unresolved_symbols", 0)),
            no_base_symbol_edits=int(item.get("no_base_symbol_edits", 0)),
            symbol_unavailable_edits=int(item.get("symbol_unavailable_edits", 0)),
            unresolved_reasons=list(item.get("unresolved_reasons", [])),
        )


@dataclass(frozen=True)
class DatasetInstance:
    schema_version: str
    instance_id: str
    source: str
    repo: str
    base_commit: str
    issue_title: str = ""
    problem_statement: str = ""
    query: str = ""
    issue_body: str | None = None
    gold_edit_files: list[str] = field(default_factory=list)
    gold_test_files: list[str] = field(default_factory=list)
    changed_files: list[ChangedFile] = field(default_factory=list)
    gold_edit_symbols: list[GoldSymbol] = field(default_factory=list)
    gold_support_files: list[str] = field(default_factory=list)
    gold_support_symbols: list[GoldSymbol] = field(default_factory=list)
    support_annotation_status: str = "unreviewed"
    symbol_gold_status: str = "unavailable"
    difficulty: DifficultyMetadata = field(default_factory=DifficultyMetadata)
    patch_metadata: PatchMetadata = field(default_factory=PatchMetadata)

    def __post_init__(self) -> None:
        if self.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            raise ValueError(f"Unsupported schema_version: {self.schema_version}")
        if not self.problem_statement and self.issue_body:
            object.__setattr__(self, "problem_statement", self.issue_body)
        if not self.query and self.problem_statement:
            object.__setattr__(self, "query", self.problem_statement.strip())
        for field_name in ("instance_id", "source", "repo", "base_commit", "query"):
            if not getattr(self, field_name):
                raise ValueError(f"DatasetInstance.{field_name} is required")
        object.__setattr__(self, "gold_edit_files", dedupe_paths(self.gold_edit_files))
        object.__setattr__(self, "gold_test_files", dedupe_paths(self.gold_test_files))
        object.__setattr__(self, "gold_support_files", dedupe_paths(self.gold_support_files))
        object.__setattr__(self, "gold_edit_symbols", dedupe_symbols(self.gold_edit_symbols))
        object.__setattr__(self, "gold_support_symbols", dedupe_symbols(self.gold_support_symbols))
        object.__setattr__(self, "changed_files", self._dedupe_changed_files(self.changed_files))
        if self.symbol_gold_status not in SYMBOL_GOLD_STATUSES:
            raise ValueError(f"Unsupported symbol_gold_status: {self.symbol_gold_status}")
        invalid = [symbol.symbol_type for symbol in self.gold_edit_symbols if symbol.symbol_type not in GOLD_SYMBOL_TYPES]
        if invalid:
            raise ValueError(f"gold_edit_symbols only supports function/method/class, got: {invalid}")

    @staticmethod
    def _dedupe_changed_files(files: list[ChangedFile]) -> list[ChangedFile]:
        seen: set[tuple[str | None, str | None, str]] = set()
        result: list[ChangedFile] = []
        for changed in files:
            key = (changed.old_path, changed.new_path, changed.change_type)
            if key not in seen:
                seen.add(key)
                result.append(changed)
        return result

    def to_dict(self) -> dict[str, Any]:
        data = {
            "schema_version": self.schema_version,
            "instance_id": self.instance_id,
            "source": self.source,
            "repo": self.repo,
            "base_commit": self.base_commit,
            "issue_title": self.issue_title,
            "problem_statement": self.problem_statement,
            "query": self.query,
            "gold_edit_files": list(self.gold_edit_files),
            "gold_test_files": list(self.gold_test_files),
            "changed_files": [item.to_dict() for item in self.changed_files],
            "gold_edit_symbols": [item.to_dict() for item in self.gold_edit_symbols],
            "gold_support_files": list(self.gold_support_files),
            "gold_support_symbols": [item.to_dict() for item in self.gold_support_symbols],
            "support_annotation_status": self.support_annotation_status,
            "symbol_gold_status": self.symbol_gold_status,
            "difficulty": self.difficulty.to_dict(),
            "patch_metadata": self.patch_metadata.to_dict(),
        }
        if self.issue_body is not None:
            data["issue_body"] = self.issue_body
        return data

    @classmethod
    def from_dict(cls, item: dict[str, Any]) -> "DatasetInstance":
        problem_statement = item.get("problem_statement", "")
        issue_body = item.get("issue_body")
        if not problem_statement and issue_body:
            problem_statement = issue_body
        return cls(
            schema_version=item.get("schema_version", SCHEMA_VERSION),
            instance_id=item["instance_id"],
            source=item["source"],
            repo=item["repo"],
            base_commit=item["base_commit"],
            issue_title=item.get("issue_title", ""),
            problem_statement=problem_statement,
            query=item["query"],
            issue_body=issue_body,
            gold_edit_files=list(item.get("gold_edit_files", [])),
            gold_test_files=list(item.get("gold_test_files", [])),
            changed_files=[ChangedFile.from_dict(x) for x in item.get("changed_files", [])],
            gold_edit_symbols=[GoldSymbol.from_dict(x) for x in item.get("gold_edit_symbols", [])],
            gold_support_files=list(item.get("gold_support_files", [])),
            gold_support_symbols=[GoldSymbol.from_dict(x) for x in item.get("gold_support_symbols", [])],
            support_annotation_status=item.get("support_annotation_status", "unreviewed"),
            symbol_gold_status=item.get("symbol_gold_status", "unavailable"),
            difficulty=DifficultyMetadata.from_dict(item.get("difficulty")),
            patch_metadata=PatchMetadata.from_dict(item.get("patch_metadata")),
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "DatasetInstance":
        return cls.from_dict(json.loads(text))


def load_dataset_instances_jsonl(path: str | Path) -> list[DatasetInstance]:
    instances: list[DatasetInstance] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                instances.append(DatasetInstance.from_json(line))
    return instances
