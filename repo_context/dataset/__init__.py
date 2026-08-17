"""Dataset utilities for RepoContext evaluation instances."""

from .gold import PatchGoldExtraction, extract_edit_gold
from .patch import DiffParseError, FileDiff, DiffHunk, parse_unified_diff
from .repository import RepoPreparationResult, prepare_repository
from .schema import (
    SCHEMA_VERSION,
    ChangedFile,
    DatasetInstance,
    DifficultyMetadata,
    GoldSymbol,
    PatchMetadata,
)
from .swebench import SwebenchTask, convert_task_to_dataset_instance, parse_swebench_row

__all__ = [
    "SCHEMA_VERSION",
    "ChangedFile",
    "DatasetInstance",
    "DiffParseError",
    "DiffHunk",
    "DifficultyMetadata",
    "FileDiff",
    "GoldSymbol",
    "PatchGoldExtraction",
    "PatchMetadata",
    "RepoPreparationResult",
    "SwebenchTask",
    "convert_task_to_dataset_instance",
    "extract_edit_gold",
    "parse_swebench_row",
    "parse_unified_diff",
    "prepare_repository",
]
