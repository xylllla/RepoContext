from __future__ import annotations

from dataclasses import dataclass

from .retrievers import RetrievalResult


@dataclass(frozen=True)
class QueryExample:
    query: str
    gold_files: list[str]
    gold_symbols: list[str]


def file_relevant(result: RetrievalResult, example: QueryExample) -> bool:
    return result.chunk.file_path in set(example.gold_files)


def symbol_relevant(result: RetrievalResult, example: QueryExample) -> bool:
    return bool(result.chunk.symbol and result.chunk.symbol in set(example.gold_symbols))


def is_relevant(result: RetrievalResult, example: QueryExample) -> bool:
    return symbol_relevant(result, example) or file_relevant(result, example)


def hit_at_k(results: list[RetrievalResult], example: QueryExample, k: int, mode: str = "any") -> float:
    if mode == "symbol" and not example.gold_symbols:
        return 0.0
    if mode == "file" and not example.gold_files:
        return 0.0
    for r in results[:k]:
        if mode == "symbol" and symbol_relevant(r, example):
            return 1.0
        if mode == "file" and file_relevant(r, example):
            return 1.0
        if mode == "any" and is_relevant(r, example):
            return 1.0
    return 0.0


def mrr_at_k(results: list[RetrievalResult], example: QueryExample, k: int, mode: str = "any") -> float:
    for rank, result in enumerate(results[:k], start=1):
        if mode == "symbol" and symbol_relevant(result, example):
            return 1.0 / rank
        if mode == "file" and file_relevant(result, example):
            return 1.0 / rank
        if mode == "any" and is_relevant(result, example):
            return 1.0 / rank
    return 0.0
