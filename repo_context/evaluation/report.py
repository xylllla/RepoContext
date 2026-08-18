from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_evaluation_artifacts(results: dict[str, dict[str, Any]], output_dir: str | Path) -> dict[str, Path]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, Path] = {}

    for method, result in results.items():
        path = output / f"{method}.json"
        path.write_text(_json(result), encoding="utf-8")
        artifacts[method] = path

    comparison = {
        "methods": {
            method: {
                "evaluation_protocol_version": result.get("evaluation_protocol_version"),
                "requested_method": result.get("requested_method"),
                "method_id": result.get("method_id"),
                "display_name": result.get("display_name"),
                "method_family": result.get("method_family"),
                "method_config": result.get("method_config", {}),
                "top_k": result.get("top_k"),
                "random_note": result.get("random_note"),
                "aggregate": result.get("aggregate", {}),
            }
            for method, result in results.items()
        }
    }
    comparison_path = output / "comparison.json"
    comparison_path.write_text(_json(comparison), encoding="utf-8")
    artifacts["comparison"] = comparison_path
    return artifacts


def write_comparison_from_artifacts(
    method_artifacts: dict[str, str | Path], output_path: str | Path
) -> Path:
    comparison = {"methods": {}}
    for method, artifact in method_artifacts.items():
        path = Path(artifact)
        result = json.loads(path.read_text(encoding="utf-8"))
        comparison["methods"][method] = {
            "artifact_path": str(path),
            "evaluation_protocol_version": result.get("evaluation_protocol_version"),
            "requested_method": result.get("requested_method"),
            "method_id": result.get("method_id"),
            "display_name": result.get("display_name"),
            "method_family": result.get("method_family"),
            "method_config": result.get("method_config", {}),
            "top_k": result.get("top_k"),
            "random_note": result.get("random_note"),
            "aggregate": result.get("aggregate", {}),
        }

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(_json(comparison), encoding="utf-8")
    return output


def _json(item: Any) -> str:
    return json.dumps(item, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
