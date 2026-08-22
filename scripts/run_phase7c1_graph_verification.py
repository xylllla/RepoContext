from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.repository import prepare_repository  # noqa: E402
from repo_context.evaluation.phase7c1 import (  # noqa: E402
    build_implementation_manifest,
    build_relation_summary,
    build_resolution_diagnostics,
    frozen_case_check,
    load_phase7c1_dev30,
    render_frozen_case_checks,
    verify_frozen_design_identity,
    write_json,
)
from repo_context.index import RepoIndex  # noqa: E402
from repo_context.structure_graph import (  # noqa: E402
    build_structure_graph,
    graph_diagnostics,
    graph_signature_sha256,
)

FROZEN_CASE_IDS = (
    "psf__requests-1724",
    "pydata__xarray-3095",
    "pylint-dev__pylint-4604",
    "pydata__xarray-3677",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build Phase 7C.1 Dev30 structural graph diagnostics without retrieval metrics."
    )
    parser.add_argument("--dataset", default="data/dataset_v1/final/dev.jsonl")
    parser.add_argument("--output-dir", default="data/phase7c1")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--git-timeout", type=int, default=1800)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    hashes = verify_frozen_design_identity(ROOT)
    instances = load_phase7c1_dev30(args.dataset)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    records: list[dict[str, object]] = []
    case_graphs = {}
    for position, instance in enumerate(instances, start=1):
        repository = prepare_repository(
            instance.repo,
            instance.base_commit,
            cache_dir=args.cache_dir,
            timeout=args.git_timeout,
        )
        if not repository.ok or repository.path is None:
            raise RuntimeError(
                f"Repository preparation failed for {instance.instance_id}: "
                f"{repository.status}: {repository.reason}"
            )
        index = RepoIndex.build(repository.path)
        graph = build_structure_graph(index)
        record = graph_diagnostics(graph)
        record.update(
            {
                "instance_id": instance.instance_id,
                "repo": instance.repo,
                "base_commit": instance.base_commit,
                "graph_node_count": len(graph.nodes),
                "node_count_matches_candidates": len(graph.nodes) == len(index.chunks),
                "import_forward_edge_count": len(graph.import_forward_edges),
                "import_reverse_edge_count": len(graph.import_reverse_edges),
                "graph_signature_sha256": graph_signature_sha256(graph),
            }
        )
        records.append(record)
        if instance.instance_id in FROZEN_CASE_IDS:
            case_graphs[instance.instance_id] = graph
        print(f"{position:02d}/30 {instance.instance_id}: candidates={len(index.chunks)}")

    if set(case_graphs) != set(FROZEN_CASE_IDS):
        missing = sorted(set(FROZEN_CASE_IDS) - set(case_graphs))
        raise RuntimeError(f"Frozen diagnostic cases missing from Dev30: {missing}")

    graph_stats_path = output_dir / "graph_stats.jsonl"
    graph_stats_path.write_text(
        "".join(json.dumps(record, sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
    )
    write_json(output_dir / "relation_summary.json", build_relation_summary(records))
    write_json(output_dir / "resolution_diagnostics.json", build_resolution_diagnostics(records))
    checks = [frozen_case_check(instance_id, case_graphs[instance_id]) for instance_id in FROZEN_CASE_IDS]
    (output_dir / "frozen_case_graph_checks.md").write_text(
        render_frozen_case_checks(checks),
        encoding="utf-8",
    )
    write_json(output_dir / "implementation_manifest.json", build_implementation_manifest(hashes))

    print(f"graph_stats: {graph_stats_path}")
    print(f"task_count: {len(records)}")
    print("retrieval_metrics_computed: false")
    print("test90_accessed: false")
    print("phase7c_grid_executed: false")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
