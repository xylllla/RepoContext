from __future__ import annotations

import ast
import hashlib
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from statistics import median
from typing import Iterable, Iterator

from .dataset.schema import normalize_repo_path
from .evaluation.phase7b import STRUCTURAL_RELATIONS, classify_candidate_role
from .index import RepoIndex
from .retrievers import candidate_identity
from .schema import CodeChunk

CandidateIdentity = tuple[str, str, str, int, int]
FORMAL_CHUNK_TYPES = frozenset({"class", "function", "method"})
ACCEPTED_CALL_REASONS = frozenset({"same_owner", "same_file", "imported_module"})
CALL_RESOLUTION_REASONS = (
    "same_owner",
    "same_file",
    "imported_module",
    "ambiguous",
    "unresolved",
    "self_loop_rejected",
)


@dataclass(frozen=True)
class TrueCall:
    basename: str
    qualifier: str | None
    line: int


@dataclass(frozen=True)
class ImportBinding:
    file_path: str
    scope: str
    line: int
    binding: str
    requested_module: str
    resolved_module: str | None
    imported_symbol: str | None
    lookup_keys: tuple[str, ...]
    reason: str

    @property
    def resolved(self) -> bool:
        return self.resolved_module is not None


@dataclass(frozen=True)
class CallResolution:
    caller: CandidateIdentity
    call: TrueCall
    reason: str
    target: CandidateIdentity | None = None


@dataclass(frozen=True)
class ParseFailure:
    file_path: str
    exception_type: str
    exception_class: str
    exception_message: str
    line: int | None
    reason_category: str


@dataclass(frozen=True)
class GraphValidation:
    errors: tuple[str, ...]
    self_loop_count: int
    invalid_edge_count: int

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass
class StructuralGraph:
    nodes: dict[CandidateIdentity, CodeChunk]
    adjacency: dict[str, dict[CandidateIdentity, frozenset[CandidateIdentity]]]
    same_file_groups: dict[str, tuple[CandidateIdentity, ...]]
    call_resolutions: tuple[CallResolution, ...] = ()
    import_resolutions: tuple[ImportBinding, ...] = ()
    import_forward_edges: frozenset[tuple[CandidateIdentity, CandidateIdentity]] = frozenset()
    import_reverse_edges: frozenset[tuple[CandidateIdentity, CandidateIdentity]] = frozenset()
    parse_failures: tuple[ParseFailure, ...] = ()

    def targets(self, source: CandidateIdentity, relation: str) -> tuple[CandidateIdentity, ...]:
        self._require_relation(relation)
        if relation == "same_file":
            chunk = self.nodes[source]
            group = self.same_file_groups.get(normalize_repo_path(chunk.file_path), ())
            return tuple(target for target in group if target != source)
        return tuple(sorted(self.adjacency.get(relation, {}).get(source, ())))

    def out_degree(self, source: CandidateIdentity, relation: str) -> int:
        self._require_relation(relation)
        if relation == "same_file":
            chunk = self.nodes[source]
            group = self.same_file_groups.get(normalize_repo_path(chunk.file_path), ())
            return max(0, len(group) - 1)
        return len(self.adjacency.get(relation, {}).get(source, ()))

    def has_edge(self, relation: str, source: CandidateIdentity, target: CandidateIdentity) -> bool:
        self._require_relation(relation)
        if relation == "same_file":
            return (
                source != target
                and source in self.nodes
                and target in self.nodes
                and normalize_repo_path(self.nodes[source].file_path)
                == normalize_repo_path(self.nodes[target].file_path)
            )
        return target in self.adjacency.get(relation, {}).get(source, ())

    def iter_edges(
        self, relation: str
    ) -> Iterator[tuple[CandidateIdentity, CandidateIdentity]]:
        self._require_relation(relation)
        if relation == "same_file":
            for group in self.same_file_groups.values():
                for source in group:
                    for target in group:
                        if source != target:
                            yield source, target
            return
        for source in sorted(self.adjacency.get(relation, {})):
            for target in sorted(self.adjacency[relation][source]):
                yield source, target

    def edge_count(self, relation: str) -> int:
        self._require_relation(relation)
        if relation == "same_file":
            return sum(len(group) * (len(group) - 1) for group in self.same_file_groups.values())
        return sum(len(targets) for targets in self.adjacency.get(relation, {}).values())

    def role_counts(self) -> dict[str, int]:
        counts = Counter(classify_candidate_role(chunk.file_path) for chunk in self.nodes.values())
        return {
            "implementation": counts["implementation"],
            "test": counts["test"],
            "other/support": counts["other/support"],
        }

    def out_degree_statistics(self) -> dict[str, dict[str, float | int]]:
        return {
            relation: _degree_statistics(
                [self.out_degree(identity, relation) for identity in sorted(self.nodes)]
            )
            for relation in STRUCTURAL_RELATIONS
        }

    def deterministic_signature(self) -> tuple[object, ...]:
        return (
            tuple(sorted(self.nodes)),
            tuple(
                (relation, tuple(self.iter_edges(relation)))
                for relation in STRUCTURAL_RELATIONS
            ),
            tuple(self.call_resolutions),
            tuple(self.import_resolutions),
        )

    def validate(self) -> GraphValidation:
        errors: list[str] = []
        node_ids = set(self.nodes)
        self_loops = 0
        invalid_edges = 0

        for relation in STRUCTURAL_RELATIONS:
            seen: set[tuple[CandidateIdentity, CandidateIdentity]] = set()
            for source, target in self.iter_edges(relation):
                if source not in node_ids or target not in node_ids:
                    invalid_edges += 1
                    errors.append(f"{relation}: edge references a missing node")
                    continue
                if source == target:
                    self_loops += 1
                    errors.append(f"{relation}: self loop at {source}")
                if (source, target) in seen:
                    errors.append(f"{relation}: duplicate semantic edge {source} -> {target}")
                seen.add((source, target))
                if relation == "same_file":
                    if normalize_repo_path(self.nodes[source].file_path) != normalize_repo_path(
                        self.nodes[target].file_path
                    ):
                        errors.append(f"same_file crosses file identity: {source} -> {target}")
                elif relation == "same_owner" and not _share_direct_owner(
                    self.nodes[source], self.nodes[target]
                ):
                    errors.append(f"same_owner crosses owner identity: {source} -> {target}")

        call_edges = set(self.iter_edges("call"))
        reverse_edges = set(self.iter_edges("reverse_call"))
        if reverse_edges != {(target, source) for source, target in call_edges}:
            errors.append("reverse_call is not the exact inversion of call")

        return GraphValidation(tuple(errors), self_loops, invalid_edges)

    @staticmethod
    def _require_relation(relation: str) -> None:
        if relation not in STRUCTURAL_RELATIONS:
            raise ValueError(f"Unknown structural relation: {relation}")


@dataclass(frozen=True)
class _FormalCandidate:
    identity: CandidateIdentity
    chunk: CodeChunk
    basename: str
    owner: str | None
    module: str | None


@dataclass
class _FileModel:
    file_path: str
    module: str | None
    package: str | None
    tree: ast.Module | None
    formal_nodes: dict[CandidateIdentity, ast.AST] = field(default_factory=dict)
    module_imports: tuple[ImportBinding, ...] = ()
    local_imports: dict[CandidateIdentity, tuple[ImportBinding, ...]] = field(default_factory=dict)
    calls: dict[CandidateIdentity, tuple[TrueCall, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class ImportSemanticValidation:
    errors: tuple[str, ...]
    forward_edge_count: int
    reverse_edge_count: int
    union_edge_count: int
    justified_forward_edge_count: int

    @property
    def ok(self) -> bool:
        return not self.errors


class _DirectBodyVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.calls: list[TrueCall] = []
        self.import_nodes: list[ast.Import | ast.ImportFrom] = []

    def visit_Call(self, node: ast.Call) -> None:
        call = _call_from_node(node)
        if call is not None:
            self.calls.append(call)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        self.import_nodes.append(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.import_nodes.append(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        return

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return

    def visit_Lambda(self, node: ast.Lambda) -> None:
        return


def build_structure_graph(index: RepoIndex) -> StructuralGraph:
    nodes = {candidate_identity(chunk): chunk for chunk in index.chunks}
    if len(nodes) != len(index.chunks):
        raise ValueError("Candidate identities are not unique within RepoIndex")

    chunks_by_file: dict[str, list[CodeChunk]] = defaultdict(list)
    for chunk in index.chunks:
        chunks_by_file[normalize_repo_path(chunk.file_path)].append(chunk)

    module_to_files, file_to_module = _build_module_map(chunks_by_file)
    models, parse_failures = _build_file_models(
        index.repo_root,
        chunks_by_file,
        file_to_module,
        module_to_files,
    )
    formal = _formal_candidates(nodes, file_to_module)
    formal_by_basename: dict[str, list[_FormalCandidate]] = defaultdict(list)
    formal_by_module: dict[str, list[_FormalCandidate]] = defaultdict(list)
    for candidate in formal.values():
        formal_by_basename[candidate.basename].append(candidate)
        if candidate.module:
            formal_by_module[candidate.module].append(candidate)

    call_edges: set[tuple[CandidateIdentity, CandidateIdentity]] = set()
    call_resolutions: list[CallResolution] = []
    for caller_id in sorted(formal):
        caller = formal[caller_id]
        model = models.get(normalize_repo_path(caller.chunk.file_path))
        if model is None:
            continue
        context = _merge_import_context(model.module_imports, model.local_imports.get(caller_id, ()))
        for call in model.calls.get(caller_id, ()):
            target, reason = _resolve_call(
                caller,
                call,
                formal_by_basename,
                formal_by_module,
                context,
            )
            target_id = target.identity if target is not None else None
            call_resolutions.append(CallResolution(caller_id, call, reason, target_id))
            if target_id is not None:
                call_edges.add((caller_id, target_id))

    reverse_edges = {(target, source) for source, target in call_edges}
    owner_edges = _same_owner_edges(nodes)
    import_forward = _import_forward_edges(nodes, models, module_to_files, chunks_by_file)
    import_reverse = {(target, source) for source, target in import_forward}
    import_edges = import_forward | import_reverse

    same_file_groups = {
        file_path: tuple(sorted(candidate_identity(chunk) for chunk in chunks))
        for file_path, chunks in sorted(chunks_by_file.items())
    }
    adjacency = {
        "call": _freeze_adjacency(call_edges),
        "reverse_call": _freeze_adjacency(reverse_edges),
        "import_module": _freeze_adjacency(import_edges),
        "same_owner": _freeze_adjacency(owner_edges),
    }
    imports = {
        binding
        for model in models.values()
        for binding in (*model.module_imports, *(b for values in model.local_imports.values() for b in values))
    }
    graph = StructuralGraph(
        nodes=nodes,
        adjacency=adjacency,
        same_file_groups=same_file_groups,
        call_resolutions=tuple(sorted(call_resolutions, key=_call_resolution_sort_key)),
        import_resolutions=tuple(sorted(imports, key=_import_binding_sort_key)),
        import_forward_edges=frozenset(import_forward),
        import_reverse_edges=frozenset(import_reverse),
        parse_failures=tuple(sorted(parse_failures, key=lambda item: item.file_path)),
    )
    validation = graph.validate()
    if not validation.ok:
        raise ValueError("Invalid structural graph: " + "; ".join(validation.errors[:10]))
    return graph


def graph_diagnostics(graph: StructuralGraph) -> dict[str, object]:
    validation = graph.validate()
    reasons = Counter(item.reason for item in graph.call_resolutions)
    resolved_calls = sum(reasons[reason] for reason in ACCEPTED_CALL_REASONS)
    import_resolved = sum(binding.resolved for binding in graph.import_resolutions)
    return {
        "candidate_count": len(graph.nodes),
        "role_counts": graph.role_counts(),
        "edge_counts": {relation: graph.edge_count(relation) for relation in STRUCTURAL_RELATIONS},
        "call_extraction_count": len(graph.call_resolutions),
        "call_resolved_count": resolved_calls,
        "call_ambiguous_count": reasons["ambiguous"],
        "call_unresolved_count": reasons["unresolved"] + reasons["self_loop_rejected"],
        "call_resolution_reasons": {reason: reasons[reason] for reason in CALL_RESOLUTION_REASONS},
        "import_resolved_count": import_resolved,
        "import_unresolved_count": len(graph.import_resolutions) - import_resolved,
        "out_degree": graph.out_degree_statistics(),
        "self_loop_count": validation.self_loop_count,
        "invalid_edge_count": validation.invalid_edge_count,
        "parse_failure_count": len(graph.parse_failures),
    }


def diagnose_graph_parse_failure(path: str | Path, file_path: str) -> ParseFailure | None:
    try:
        _load_graph_ast(Path(path))
    except Exception as exc:  # Diagnostic reproduction must retain unexpected parser failures.
        return _parse_failure_from_exception(file_path, exc)
    return None


def applicable_resolved_import_modules(
    graph: StructuralGraph,
) -> dict[CandidateIdentity, frozenset[str]]:
    module_bindings: dict[str, set[str]] = defaultdict(set)
    local_bindings: dict[tuple[str, str], set[str]] = defaultdict(set)
    for binding in graph.import_resolutions:
        if not binding.resolved_module:
            continue
        file_path = normalize_repo_path(binding.file_path)
        if binding.scope == "<module>":
            module_bindings[file_path].add(binding.resolved_module)
        else:
            local_bindings[(file_path, binding.scope)].add(binding.resolved_module)

    applicable: dict[CandidateIdentity, frozenset[str]] = {}
    for identity, chunk in graph.nodes.items():
        file_path = normalize_repo_path(chunk.file_path)
        modules = set(module_bindings.get(file_path, ()))
        modules.update(local_bindings.get((file_path, _identity_label(identity)), ()))
        applicable[identity] = frozenset(modules)
    return applicable


def validate_import_semantics(graph: StructuralGraph) -> ImportSemanticValidation:
    errors: list[str] = []
    node_ids = set(graph.nodes)
    applicable = applicable_resolved_import_modules(graph)
    module_to_files: dict[str, set[str]] = defaultdict(set)
    for chunk in graph.nodes.values():
        file_path = normalize_repo_path(chunk.file_path)
        module = _module_name(file_path)
        if module:
            module_to_files[module].add(file_path)

    justified = 0
    for source, target in graph.import_forward_edges:
        if source not in node_ids or target not in node_ids:
            errors.append("import_forward edge references a missing node")
            continue
        if source == target:
            errors.append(f"import_forward self loop: {source}")
            continue
        target_path = normalize_repo_path(graph.nodes[target].file_path)
        target_module = _module_name(target_path)
        if target_module not in applicable.get(source, frozenset()):
            errors.append(f"import_forward edge lacks a resolved binding: {source} -> {target}")
            continue
        if module_to_files.get(target_module, set()) != {target_path}:
            errors.append(f"import_forward target module is not unique: {source} -> {target}")
            continue
        justified += 1

    if len(graph.import_reverse_edges) != len(graph.import_forward_edges) or any(
        (target, source) not in graph.import_reverse_edges
        for source, target in graph.import_forward_edges
    ):
        errors.append("import_reverse_edges is not the exact inversion of import_forward_edges")

    union_count = graph.edge_count("import_module")
    expected_count = len(graph.import_forward_edges | graph.import_reverse_edges)
    if union_count != expected_count:
        errors.append("import_module adjacency count differs from forward/reverse union")
    else:
        for source, target in graph.import_forward_edges:
            if not graph.has_edge("import_module", source, target):
                errors.append("import_module adjacency omits a forward edge")
                break
        for source, target in graph.import_reverse_edges:
            if not graph.has_edge("import_module", source, target):
                errors.append("import_module adjacency omits a reverse edge")
                break
        if not errors:
            for source, target in graph.iter_edges("import_module"):
                if (
                    (source, target) not in graph.import_forward_edges
                    and (source, target) not in graph.import_reverse_edges
                ):
                    errors.append("import_module adjacency contains a non-import edge")
                    break

    return ImportSemanticValidation(
        errors=tuple(errors),
        forward_edge_count=len(graph.import_forward_edges),
        reverse_edge_count=len(graph.import_reverse_edges),
        union_edge_count=union_count,
        justified_forward_edge_count=justified,
    )


def graph_signature_sha256(graph: StructuralGraph) -> str:
    digest = hashlib.sha256()
    for identity in sorted(graph.nodes):
        digest.update(repr(identity).encode("utf-8"))
        digest.update(b"\n")
    for relation in STRUCTURAL_RELATIONS:
        for source, target in graph.iter_edges(relation):
            digest.update(relation.encode("ascii"))
            digest.update(repr((source, target)).encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


def _build_module_map(
    chunks_by_file: dict[str, list[CodeChunk]],
) -> tuple[dict[str, tuple[str, ...]], dict[str, str | None]]:
    module_to_files_mutable: dict[str, set[str]] = defaultdict(set)
    file_to_module: dict[str, str | None] = {}
    for file_path in sorted(chunks_by_file):
        module = _module_name(file_path)
        file_to_module[file_path] = module
        if module:
            module_to_files_mutable[module].add(file_path)
    module_to_files = {
        module: tuple(sorted(paths))
        for module, paths in sorted(module_to_files_mutable.items())
    }
    return module_to_files, file_to_module


def _module_name(file_path: str) -> str | None:
    path = PurePosixPath(normalize_repo_path(file_path))
    if path.suffix != ".py":
        return None
    parts = list(path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts) or None


def _package_name(file_path: str, module: str | None) -> str | None:
    if module is None:
        return None
    if PurePosixPath(file_path).name == "__init__.py":
        return module
    return module.rpartition(".")[0] or None


def _load_graph_ast(path: Path) -> ast.Module:
    source = path.read_text(encoding="utf-8", errors="ignore")
    return ast.parse(source)


def _parse_failure_from_exception(file_path: str, exc: Exception) -> ParseFailure:
    if isinstance(exc, SyntaxError):
        exception_type = "SyntaxError"
        reason = "syntax_incompatible"
        line = exc.lineno
    elif isinstance(exc, OSError):
        exception_type = "OSError"
        reason = "missing_file" if isinstance(exc, FileNotFoundError) else "file_io"
        line = None
    else:
        exception_type = "other"
        reason = "parser_bug_candidate"
        line = getattr(exc, "lineno", None)
    return ParseFailure(
        file_path=normalize_repo_path(file_path),
        exception_type=exception_type,
        exception_class=type(exc).__name__,
        exception_message=str(exc),
        line=line,
        reason_category=reason,
    )


def _build_file_models(
    repo_root: Path,
    chunks_by_file: dict[str, list[CodeChunk]],
    file_to_module: dict[str, str | None],
    module_to_files: dict[str, tuple[str, ...]],
) -> tuple[dict[str, _FileModel], list[ParseFailure]]:
    models: dict[str, _FileModel] = {}
    parse_failures: list[ParseFailure] = []
    for file_path in sorted(chunks_by_file):
        module = file_to_module[file_path]
        model = _FileModel(
            file_path=file_path,
            module=module,
            package=_package_name(file_path, module),
            tree=None,
        )
        models[file_path] = model
        path = repo_root / PurePosixPath(file_path)
        try:
            tree = _load_graph_ast(path)
        except (OSError, SyntaxError) as exc:
            parse_failures.append(_parse_failure_from_exception(file_path, exc))
            continue
        model.tree = tree
        model.formal_nodes = _match_formal_nodes(tree, chunks_by_file[file_path])

        module_visitor = _DirectBodyVisitor()
        for statement in tree.body:
            module_visitor.visit(statement)
        model.module_imports = tuple(
            _resolve_import_nodes(
                module_visitor.import_nodes,
                file_path=file_path,
                scope="<module>",
                package=model.package,
                module_to_files=module_to_files,
            )
        )

        for identity, node in sorted(model.formal_nodes.items()):
            visitor = _DirectBodyVisitor()
            for statement in getattr(node, "body", ()):
                visitor.visit(statement)
            model.calls[identity] = tuple(visitor.calls)
            model.local_imports[identity] = tuple(
                _resolve_import_nodes(
                    visitor.import_nodes,
                    file_path=file_path,
                    scope=_identity_label(identity),
                    package=model.package,
                    module_to_files=module_to_files,
                )
            )
    return models, parse_failures


def _match_formal_nodes(
    tree: ast.Module,
    chunks: Iterable[CodeChunk],
) -> dict[CandidateIdentity, ast.AST]:
    by_key: dict[tuple[str, str, int], list[CandidateIdentity]] = defaultdict(list)
    for chunk in chunks:
        if chunk.chunk_type in FORMAL_CHUNK_TYPES:
            by_key[(chunk.chunk_type, chunk.symbol, chunk.start_line)].append(candidate_identity(chunk))

    result: dict[CandidateIdentity, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            _bind_ast_node(result, by_key, "class", node.name, node)
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _bind_ast_node(result, by_key, "method", f"{node.name}.{child.name}", child)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _bind_ast_node(result, by_key, "function", node.name, node)
    return result


def _bind_ast_node(
    result: dict[CandidateIdentity, ast.AST],
    by_key: dict[tuple[str, str, int], list[CandidateIdentity]],
    chunk_type: str,
    symbol: str,
    node: ast.AST,
) -> None:
    matches = by_key.get((chunk_type, symbol, getattr(node, "lineno", -1)), ())
    if len(matches) == 1:
        result[matches[0]] = node


def _formal_candidates(
    nodes: dict[CandidateIdentity, CodeChunk],
    file_to_module: dict[str, str | None],
) -> dict[CandidateIdentity, _FormalCandidate]:
    result: dict[CandidateIdentity, _FormalCandidate] = {}
    for identity, chunk in nodes.items():
        if chunk.chunk_type not in FORMAL_CHUNK_TYPES:
            continue
        owner = None
        if chunk.chunk_type == "method":
            owner = str(chunk.metadata.get("parent") or chunk.symbol.rpartition(".")[0]) or None
        result[identity] = _FormalCandidate(
            identity=identity,
            chunk=chunk,
            basename=chunk.symbol.rsplit(".", 1)[-1],
            owner=owner,
            module=file_to_module.get(normalize_repo_path(chunk.file_path)),
        )
    return result


def _resolve_call(
    caller: _FormalCandidate,
    call: TrueCall,
    by_basename: dict[str, list[_FormalCandidate]],
    by_module: dict[str, list[_FormalCandidate]],
    imports: tuple[ImportBinding, ...],
) -> tuple[_FormalCandidate | None, str]:
    basename_matches = by_basename.get(call.basename, ())
    caller_path = normalize_repo_path(caller.chunk.file_path)

    if caller.owner:
        owner_matches = [
            candidate
            for candidate in basename_matches
            if normalize_repo_path(candidate.chunk.file_path) == caller_path
            and candidate.owner == caller.owner
            and candidate.chunk.chunk_type == "method"
        ]
        decision = _unique_resolution(caller, owner_matches, "same_owner")
        if decision is not None:
            return decision

    same_file = [
        candidate
        for candidate in basename_matches
        if normalize_repo_path(candidate.chunk.file_path) == caller_path
    ]
    decision = _unique_resolution(caller, same_file, "same_file")
    if decision is not None:
        return decision

    imported, import_ambiguous = _imported_call_candidates(call, imports, by_module)
    if import_ambiguous or len(imported) > 1:
        return None, "ambiguous"
    if len(imported) == 1:
        if imported[0].identity == caller.identity:
            return None, "self_loop_rejected"
        return imported[0], "imported_module"
    return None, "unresolved"


def _unique_resolution(
    caller: _FormalCandidate,
    matches: list[_FormalCandidate],
    reason: str,
) -> tuple[_FormalCandidate | None, str] | None:
    if len(matches) > 1:
        return None, "ambiguous"
    if len(matches) == 1:
        if matches[0].identity == caller.identity:
            return None, "self_loop_rejected"
        return matches[0], reason
    return None


def _imported_call_candidates(
    call: TrueCall,
    imports: tuple[ImportBinding, ...],
    by_module: dict[str, list[_FormalCandidate]],
) -> tuple[list[_FormalCandidate], bool]:
    resolved = [binding for binding in imports if binding.resolved]
    modules_and_names: list[tuple[str, str]] = []

    if call.qualifier:
        matching: list[tuple[int, ImportBinding]] = []
        for binding in resolved:
            for key in binding.lookup_keys:
                if call.qualifier == key or call.qualifier.startswith(key + "."):
                    matching.append((len(key.split(".")), binding))
        if not matching:
            return [], False
        longest = max(length for length, _ in matching)
        selected = {binding for length, binding in matching if length == longest}
        targets = {(binding.resolved_module, call.basename) for binding in selected}
        if len(targets) != 1:
            return [], True
        modules_and_names.extend((module, name) for module, name in targets if module)
    else:
        direct_bindings = [
            binding
            for binding in resolved
            if call.basename in binding.lookup_keys and binding.imported_symbol is not None
        ]
        if direct_bindings:
            targets = {
                (binding.resolved_module, binding.imported_symbol)
                for binding in direct_bindings
            }
            if len(targets) != 1:
                return [], True
            modules_and_names.extend((module, name) for module, name in targets if module and name)
        else:
            modules_and_names.extend(
                (binding.resolved_module, call.basename)
                for binding in resolved
                if binding.resolved_module
            )

    candidates = {
        candidate.identity: candidate
        for module, basename in modules_and_names
        for candidate in by_module.get(module, ())
        if candidate.basename == basename
    }
    return [candidates[identity] for identity in sorted(candidates)], False


def _resolve_import_nodes(
    nodes: Iterable[ast.Import | ast.ImportFrom],
    *,
    file_path: str,
    scope: str,
    package: str | None,
    module_to_files: dict[str, tuple[str, ...]],
) -> list[ImportBinding]:
    bindings: list[ImportBinding] = []
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                lookup = alias.asname or alias.name
                module, reason = _unique_local_module(alias.name, module_to_files)
                keys = (lookup,)
                bindings.append(
                    ImportBinding(
                        file_path=file_path,
                        scope=scope,
                        line=node.lineno,
                        binding=lookup,
                        requested_module=alias.name,
                        resolved_module=module,
                        imported_symbol=None,
                        lookup_keys=keys,
                        reason=reason,
                    )
                )
            continue

        base = _absolute_import_module(package, node.module, node.level)
        for alias in node.names:
            lookup = alias.asname or alias.name
            if alias.name == "*":
                bindings.append(
                    ImportBinding(
                        file_path=file_path,
                        scope=scope,
                        line=node.lineno,
                        binding=lookup,
                        requested_module=base or "",
                        resolved_module=None,
                        imported_symbol=None,
                        lookup_keys=(),
                        reason="dynamic_or_wildcard",
                    )
                )
                continue
            child = f"{base}.{alias.name}" if base else alias.name
            child_module, child_reason = _unique_local_module(child, module_to_files)
            if child_module is not None:
                resolved_module = child_module
                imported_symbol = None
                reason = child_reason
            else:
                resolved_module, reason = _unique_local_module(base, module_to_files)
                imported_symbol = alias.name if resolved_module is not None else None
            bindings.append(
                ImportBinding(
                    file_path=file_path,
                    scope=scope,
                    line=node.lineno,
                    binding=lookup,
                    requested_module=child,
                    resolved_module=resolved_module,
                    imported_symbol=imported_symbol,
                    lookup_keys=(lookup,),
                    reason=reason,
                )
            )
    return bindings


def _absolute_import_module(package: str | None, module: str | None, level: int) -> str | None:
    if level == 0:
        return module
    if package is None:
        return None
    parts = package.split(".") if package else []
    remove = level - 1
    if remove > 0 and remove >= len(parts):
        return None
    base_parts = parts[: len(parts) - remove]
    if module:
        base_parts.extend(module.split("."))
    return ".".join(base_parts) or None


def _unique_local_module(
    module: str | None,
    module_to_files: dict[str, tuple[str, ...]],
) -> tuple[str | None, str]:
    if not module:
        return None, "unresolved"
    paths = module_to_files.get(module, ())
    if len(paths) == 1:
        return module, "resolved_local"
    if len(paths) > 1:
        return None, "ambiguous"
    return None, "external_or_unresolved"


def _merge_import_context(*groups: Iterable[ImportBinding]) -> tuple[ImportBinding, ...]:
    return tuple(sorted({binding for group in groups for binding in group}, key=_import_binding_sort_key))


def _import_forward_edges(
    nodes: dict[CandidateIdentity, CodeChunk],
    models: dict[str, _FileModel],
    module_to_files: dict[str, tuple[str, ...]],
    chunks_by_file: dict[str, list[CodeChunk]],
) -> set[tuple[CandidateIdentity, CandidateIdentity]]:
    result: set[tuple[CandidateIdentity, CandidateIdentity]] = set()
    for source, chunk in sorted(nodes.items()):
        file_path = normalize_repo_path(chunk.file_path)
        model = models.get(file_path)
        if model is None:
            continue
        bindings = list(model.module_imports)
        bindings.extend(model.local_imports.get(source, ()))
        target_modules = sorted(
            {binding.resolved_module for binding in bindings if binding.resolved_module}
        )
        for module in target_modules:
            target_files = module_to_files.get(module, ())
            if len(target_files) != 1:
                continue
            for target_chunk in chunks_by_file.get(target_files[0], ()):
                target = candidate_identity(target_chunk)
                if source != target:
                    result.add((source, target))
    return result


def _same_owner_edges(
    nodes: dict[CandidateIdentity, CodeChunk],
) -> set[tuple[CandidateIdentity, CandidateIdentity]]:
    classes: dict[tuple[str, str], CandidateIdentity] = {}
    methods: dict[tuple[str, str], list[CandidateIdentity]] = defaultdict(list)
    for identity, chunk in nodes.items():
        file_path = normalize_repo_path(chunk.file_path)
        if chunk.chunk_type == "class":
            classes[(file_path, chunk.symbol)] = identity
        elif chunk.chunk_type == "method":
            owner = str(chunk.metadata.get("parent") or chunk.symbol.rpartition(".")[0])
            if owner:
                methods[(file_path, owner)].append(identity)

    edges: set[tuple[CandidateIdentity, CandidateIdentity]] = set()
    for owner_key, method_ids in methods.items():
        class_id = classes.get(owner_key)
        ordered_methods = sorted(method_ids)
        if class_id is not None:
            for method_id in ordered_methods:
                edges.add((class_id, method_id))
                edges.add((method_id, class_id))
        for source in ordered_methods:
            for target in ordered_methods:
                if source != target:
                    edges.add((source, target))
    return edges


def _share_direct_owner(source: CodeChunk, target: CodeChunk) -> bool:
    if normalize_repo_path(source.file_path) != normalize_repo_path(target.file_path):
        return False
    source_owner = _owner_identity(source)
    target_owner = _owner_identity(target)
    return source_owner is not None and source_owner == target_owner


def _owner_identity(chunk: CodeChunk) -> str | None:
    if chunk.chunk_type == "class":
        return chunk.symbol
    if chunk.chunk_type == "method":
        return str(chunk.metadata.get("parent") or chunk.symbol.rpartition(".")[0]) or None
    return None


def _freeze_adjacency(
    edges: Iterable[tuple[CandidateIdentity, CandidateIdentity]],
) -> dict[CandidateIdentity, frozenset[CandidateIdentity]]:
    mutable: dict[CandidateIdentity, set[CandidateIdentity]] = defaultdict(set)
    for source, target in edges:
        if source != target:
            mutable[source].add(target)
    return {source: frozenset(targets) for source, targets in sorted(mutable.items())}


def _call_from_node(node: ast.Call) -> TrueCall | None:
    if isinstance(node.func, ast.Name):
        return TrueCall(node.func.id, None, node.lineno)
    if isinstance(node.func, ast.Attribute):
        return TrueCall(node.func.attr, _attribute_qualifier(node.func.value), node.lineno)
    return None


def _attribute_qualifier(node: ast.AST) -> str | None:
    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        return ".".join(reversed(parts))
    return None


def _degree_statistics(values: list[int]) -> dict[str, float | int]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "p95": 0.0, "max": 0}
    ordered = sorted(values)
    return {
        "mean": sum(ordered) / len(ordered),
        "median": float(median(ordered)),
        "p95": _percentile(ordered, 0.95),
        "max": ordered[-1],
    }


def _percentile(ordered: list[int], proportion: float) -> float:
    position = (len(ordered) - 1) * proportion
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(ordered[lower])
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def _identity_label(identity: CandidateIdentity) -> str:
    return f"{identity[2]}:{identity[1]}:{identity[3]}"


def _call_resolution_sort_key(item: CallResolution) -> tuple[object, ...]:
    return (item.caller, item.call.line, item.call.basename, item.call.qualifier or "", item.reason, item.target or ())


def _import_binding_sort_key(item: ImportBinding) -> tuple[object, ...]:
    return (
        item.file_path,
        item.scope,
        item.line,
        item.binding,
        item.requested_module,
        item.resolved_module or "",
        item.imported_symbol or "",
    )
