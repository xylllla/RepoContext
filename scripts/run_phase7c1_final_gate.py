from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repo_context.dataset.repository import prepare_repository  # noqa: E402
from repo_context.evaluation.phase7c1 import (  # noqa: E402
    build_import_density_summary,
    build_import_task_audit,
    build_parse_failure_record,
    build_parse_failure_summary,
    load_phase7c1_dev30,
    render_parse_failure_audit,
    sha256_file,
    verify_frozen_design_identity,
    write_json,
)
from repo_context.index import RepoIndex  # noqa: E402
from repo_context.structure_graph import (  # noqa: E402
    FORMAL_CHUNK_TYPES,
    build_structure_graph,
    graph_signature_sha256,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the Phase 7C.1 parse/import final gate without retrieval metrics."
    )
    parser.add_argument("--dataset", default="data/dataset_v1/final/dev.jsonl")
    parser.add_argument("--output-dir", default="data/phase7c1")
    parser.add_argument("--cache-dir", default="data/cache/repos")
    parser.add_argument("--graph-stats", default="data/phase7c1/graph_stats.jsonl")
    parser.add_argument("--git-timeout", type=int, default=1800)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    hashes = verify_frozen_design_identity(ROOT)
    expected_signatures = _load_expected_signatures(args.graph_stats)
    instances = load_phase7c1_dev30(args.dataset)
    if set(expected_signatures) != {instance.instance_id for instance in instances}:
        raise ValueError("Current Phase 7C.1 graph signatures do not cover the exact Dev30 membership.")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    parse_records: list[dict] = []
    import_records: list[dict] = []
    signature_records: list[dict] = []
    repo_degrees: dict[str, list[int]] = defaultdict(list)
    total_candidates = 0
    total_formal_candidates = 0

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
        total_candidates += len(index.chunks)
        total_formal_candidates += sum(
            chunk.chunk_type in FORMAL_CHUNK_TYPES for chunk in index.chunks
        )

        for failure in graph.parse_failures:
            parse_records.append(build_parse_failure_record(instance, index, graph, failure))

        import_record, degrees = build_import_task_audit(instance, graph)
        import_records.append(import_record)
        repo_degrees[instance.repo].extend(degrees)

        observed_signature = graph_signature_sha256(graph)
        expected_signature = expected_signatures[instance.instance_id]
        signature_records.append(
            {
                "instance_id": instance.instance_id,
                "repo": instance.repo,
                "base_commit": instance.base_commit,
                "expected_graph_signature_sha256": expected_signature,
                "observed_graph_signature_sha256": observed_signature,
                "match": expected_signature == observed_signature,
            }
        )
        print(
            f"{position:02d}/30 {instance.instance_id}: "
            f"parse_failures={len(graph.parse_failures)} "
            f"import_semantics={'PASS' if import_record['semantic_validation_ok'] else 'BLOCK'} "
            f"signature={'MATCH' if expected_signature == observed_signature else 'MISMATCH'}"
        )

    parse_summary = build_parse_failure_summary(
        parse_records,
        total_candidate_count=total_candidates,
        total_formal_candidate_count=total_formal_candidates,
    )
    import_summary = build_import_density_summary(import_records, repo_degrees)
    signature_mismatches = [record for record in signature_records if not record["match"]]
    signature_summary = {
        "phase": "7C.1 final pre-metric gate",
        "reference_graph_stats": str(Path(args.graph_stats).as_posix()),
        "reference_graph_stats_sha256": sha256_file(args.graph_stats),
        "task_count": len(signature_records),
        "matching_signature_count": len(signature_records) - len(signature_mismatches),
        "mismatch_count": len(signature_mismatches),
        "mismatches": signature_mismatches,
        "records": signature_records,
        "gate_status": "BLOCK" if signature_mismatches else "PASS",
    }

    _write_jsonl(output_dir / "parse_failure_audit.jsonl", parse_records)
    write_json(output_dir / "parse_failure_audit_summary.json", parse_summary)
    (output_dir / "parse_failure_audit.md").write_text(
        render_parse_failure_audit(parse_summary),
        encoding="utf-8",
    )
    _write_jsonl(output_dir / "import_relation_semantic_audit.jsonl", import_records)
    write_json(output_dir / "import_relation_audit_summary.json", import_summary)
    write_json(output_dir / "graph_signature_preservation.json", signature_summary)

    blocked = any(
        summary["gate_status"] == "BLOCK"
        for summary in (parse_summary, import_summary, signature_summary)
    )
    gate_manifest = {
        "phase": "7C.1 final pre-metric gate",
        "status": "BLOCK" if blocked else "PASS",
        "design_sha256": hashes["design_sha256"],
        "spec_sha256": hashes["spec_sha256"],
        "phase7a_evidence_manifest_sha256": hashes["phase7a_evidence_manifest_sha256"],
        "parse_gate_status": parse_summary["gate_status"],
        "import_gate_status": import_summary["gate_status"],
        "graph_signature_gate_status": signature_summary["gate_status"],
        "retrieval_metrics_computed": False,
        "phase7c_grid_executed": False,
        "test90_accessed": False,
        "graph_or_ranking_semantics_changed": False,
    }
    write_json(output_dir / "final_gate_manifest.json", gate_manifest)

    print(f"parse_failure_occurrences={len(parse_records)}")
    print(f"parse_gate_status={parse_summary['gate_status']}")
    print(f"import_gate_status={import_summary['gate_status']}")
    print(f"graph_signature_matches={len(signature_records) - len(signature_mismatches)}/30")
    print("retrieval_metrics_computed=false")
    print("phase7c_grid_executed=false")
    print("test90_accessed=false")
    return 2 if blocked else 0


def _load_expected_signatures(path: str | Path) -> dict[str, str]:
    records = {}
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            item = json.loads(line)
            instance_id = item["instance_id"]
            if instance_id in records:
                raise ValueError(f"Duplicate graph signature instance_id: {instance_id}")
            records[instance_id] = item["graph_signature_sha256"]
    return records


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(record, sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
    )


if __name__ == "__main__":
    raise SystemExit(main())
