from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle


ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = ROOT / "assets"
RELEASE_DIR = ROOT / "data" / "release"
SCRIPT_PATH = "scripts/build_release_figures.py"
FINAL_METHOD_FINGERPRINT = (
    "848a40d4cb1f89a97e4f176245fc39f32c7955ee8ad56e35b5961422035f34b8"
)

METHOD_MANIFEST = ROOT / "data" / "phase7c4" / "repocontext_v1_final_manifest.json"
METHOD_SUMMARY = ROOT / "data" / "phase8b" / "method_summary.json"
EVALUATION_MANIFEST = ROOT / "data" / "phase8b" / "evaluation_manifest.json"
REPOSITORY_SLICES = ROOT / "data" / "phase8b" / "repository_slices.json"
GENERALIZATION_SUMMARY = ROOT / "data" / "phase8c" / "generalization_summary.json"
SIGNIFICANCE_TESTS = ROOT / "data" / "phase8c" / "significance_tests.json"
FINAL_EVIDENCE_MANIFEST = ROOT / "data" / "phase8c" / "final_evidence_manifest.json"

HYBRID_COLOR = "#526D82"
V1_COLOR = "#087E8B"
DEV_COLOR = "#6A6F73"
TEST_COLOR = "#0B7285"
TEXT_COLOR = "#17212B"
GRID_COLOR = "#D9E0E4"
STAGE_ONE_COLOR = "#EAF2F8"
STAGE_TWO_COLOR = "#E9F5F2"
ACCENT_COLOR = "#C84B31"


plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.titlesize": 12,
        "axes.labelsize": 10,
        "axes.edgecolor": "#87939D",
        "axes.labelcolor": TEXT_COLOR,
        "axes.titlecolor": TEXT_COLOR,
        "xtick.color": TEXT_COLOR,
        "ytick.color": TEXT_COLOR,
        "text.color": TEXT_COLOR,
        "legend.frameon": False,
        "svg.hashsalt": "repocontext-v1-release",
    }
)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")


def _validate_frozen_inputs() -> None:
    method = _load_json(METHOD_MANIFEST)
    evaluation = _load_json(EVALUATION_MANIFEST)
    evidence = _load_json(FINAL_EVIDENCE_MANIFEST)

    fingerprint = method["repocontext_v1_method_fingerprint_sha256"]
    if fingerprint != FINAL_METHOD_FINGERPRINT:
        raise RuntimeError(f"Unexpected final method fingerprint: {fingerprint}")
    if evaluation["status"] != "official_test90_evaluation_complete":
        raise RuntimeError(f"Unexpected Phase 8B status: {evaluation['status']}")
    if evidence["status"] != "final_statistical_analysis_complete":
        raise RuntimeError(f"Unexpected Phase 8C status: {evidence['status']}")
    if evidence["final_method_fingerprint"] != FINAL_METHOD_FINGERPRINT:
        raise RuntimeError("Phase 8C method fingerprint does not match the frozen method")
    forbidden = (
        "method_modified",
        "retrieval_rerun",
        "test_ranking_regenerated",
        "test_results_used_for_tuning",
        "v2_initiated",
    )
    if any(evidence[name] for name in forbidden):
        raise RuntimeError("Frozen evidence records a prohibited post-Test change")


def _save_figure(fig: plt.Figure, figure_id: str) -> list[Path]:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    svg_path = ASSETS_DIR / f"{figure_id}.svg"
    png_path = ASSETS_DIR / f"{figure_id}.png"
    fig.savefig(
        svg_path,
        format="svg",
        facecolor="white",
        bbox_inches="tight",
        metadata={"Creator": "RepoContext Phase 9B", "Date": None},
    )
    svg_lines = svg_path.read_bytes().splitlines()
    svg_path.write_bytes(b"\n".join(line.rstrip() for line in svg_lines) + b"\n")
    fig.savefig(
        png_path,
        format="png",
        dpi=220,
        facecolor="white",
        bbox_inches="tight",
        metadata={"Software": "RepoContext Phase 9B"},
    )
    plt.close(fig)
    return [svg_path, png_path]


def _node(
    ax: plt.Axes,
    center: tuple[float, float],
    size: tuple[float, float],
    text: str,
    *,
    facecolor: str,
    edgecolor: str,
    fontsize: float = 9.5,
    linewidth: float = 1.4,
) -> None:
    x, y = center
    width, height = size
    patch = FancyBboxPatch(
        (x - width / 2, y - height / 2),
        width,
        height,
        boxstyle="round,pad=0.008,rounding_size=0.012",
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=linewidth,
        zorder=3,
    )
    ax.add_patch(patch)
    ax.text(x, y, text, ha="center", va="center", fontsize=fontsize, zorder=4)


def _arrow(
    ax: plt.Axes,
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    color: str = "#65727D",
) -> None:
    ax.add_patch(
        FancyArrowPatch(
            start,
            end,
            arrowstyle="-|>",
            mutation_scale=16,
            linewidth=1.55,
            color=color,
            shrinkA=1,
            shrinkB=1,
            zorder=5,
        )
    )


def build_method_overview() -> tuple[list[Path], list[Path], list[str]]:
    manifest = _load_json(METHOD_MANIFEST)
    semantic = manifest["final_method_semantic_configuration"]
    stage_one = semantic["stage_1"]
    stage_two = semantic["stage_2"]
    params = stage_two["parameters"]
    relations = stage_two["relations"]

    fig, ax = plt.subplots(figsize=(17.2, 5.2))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    ax.add_patch(
        Rectangle(
            (0.135, 0.16),
            0.39,
            0.70,
            facecolor=STAGE_ONE_COLOR,
            edgecolor="#B8CDD9",
            linewidth=1.0,
            zorder=0,
        )
    )
    ax.add_patch(
        Rectangle(
            (0.54, 0.16),
            0.37,
            0.70,
            facecolor=STAGE_TWO_COLOR,
            edgecolor="#B8D6CF",
            linewidth=1.0,
            zorder=0,
        )
    )
    ax.text(
        0.15,
        0.82,
        "STAGE 1  ·  Hybrid lexical-semantic retrieval",
        fontsize=11,
        fontweight="bold",
        color="#244B5A",
    )
    ax.text(
        0.555,
        0.82,
        "STAGE 2  ·  Structure + role reranking",
        fontsize=11,
        fontweight="bold",
        color="#205B50",
    )

    _node(
        ax,
        (0.065, 0.50),
        (0.105, 0.22),
        "Natural-language\ntask",
        facecolor="#FFFFFF",
        edgecolor="#60717E",
        fontsize=10,
    )
    _node(
        ax,
        (0.20, 0.62),
        (0.095, 0.17),
        "BM25",
        facecolor="#FFFFFF",
        edgecolor="#3D6F8E",
    )
    _node(
        ax,
        (0.20, 0.36),
        (0.105, 0.17),
        "CodeRankEmbed",
        facecolor="#FFFFFF",
        edgecolor="#3D6F8E",
        fontsize=9,
    )
    _node(
        ax,
        (0.345, 0.50),
        (0.11, 0.20),
        f"Hybrid RRF\nk = {stage_one['rrf']['k']}",
        facecolor="#DCEAF3",
        edgecolor="#2E6688",
        fontsize=9.5,
    )
    _node(
        ax,
        (0.475, 0.50),
        (0.085, 0.20),
        f"Top-{params['K_seed']}\nseeds",
        facecolor="#FFFFFF",
        edgecolor="#2E6688",
        fontsize=9.5,
    )
    _node(
        ax,
        (0.60, 0.50),
        (0.105, 0.23),
        "Conservative\nrepository\nrelations",
        facecolor="#FFFFFF",
        edgecolor="#2E7D6E",
        fontsize=8.8,
    )
    _node(
        ax,
        (0.725, 0.50),
        (0.095, 0.20),
        "One-hop\npropagation",
        facecolor="#DDF0EB",
        edgecolor="#2E7D6E",
        fontsize=9.2,
    )
    _node(
        ax,
        (0.84, 0.50),
        (0.105, 0.20),
        "Role-aware\nreranking",
        facecolor="#FFFFFF",
        edgecolor="#2E7D6E",
        fontsize=9.2,
    )
    _node(
        ax,
        (0.955, 0.50),
        (0.075, 0.22),
        "Ranked\ncode\ncontext",
        facecolor="#EAF1F2",
        edgecolor="#526D82",
        fontsize=8.8,
    )

    _arrow(ax, (0.118, 0.54), (0.151, 0.61))
    _arrow(ax, (0.118, 0.46), (0.147, 0.37))
    _arrow(ax, (0.248, 0.62), (0.289, 0.53))
    _arrow(ax, (0.253, 0.36), (0.289, 0.47))
    _arrow(ax, (0.400, 0.50), (0.432, 0.50))
    _arrow(ax, (0.518, 0.50), (0.547, 0.50))
    _arrow(ax, (0.653, 0.50), (0.677, 0.50))
    _arrow(ax, (0.773, 0.50), (0.787, 0.50))
    _arrow(ax, (0.893, 0.50), (0.916, 0.50))

    relation_text = "  ·  ".join(relations)
    ax.text(
        0.725,
        0.245,
        relation_text,
        ha="center",
        va="center",
        fontsize=8.2,
        color="#35534E",
    )
    ax.text(
        0.725,
        0.105,
        (
            f"Frozen parameters: K_seed = {params['K_seed']}   |   "
            f"lambda_struct = {params['lambda_struct']}   |   "
            f"lambda_role = {params['lambda_role']}   |   structural denominator = "
            f"{stage_two['fixed_structural_denominator']}"
        ),
        ha="center",
        va="center",
        fontsize=9.2,
        color="#3E4B53",
    )
    ax.set_title(
        "RepoContext-v1: frozen two-stage retrieval architecture",
        fontsize=14,
        fontweight="bold",
        pad=12,
    )
    fig.subplots_adjust(left=0.015, right=0.985, top=0.90, bottom=0.03)

    outputs = _save_figure(fig, "fig1_method_overview")
    metrics = [
        "K_seed",
        "lambda_struct",
        "lambda_role",
        "fixed_structural_denominator",
        "relations",
    ]
    return outputs, [METHOD_MANIFEST], metrics


def _method_rows() -> dict[str, dict[str, Any]]:
    summary = _load_json(METHOD_SUMMARY)
    if summary["file_denominator"] != 90 or summary["complete_symbol_denominator"] != 66:
        raise RuntimeError("Unexpected Phase 8B metric denominator")
    return {row["Method"]: row for row in summary["primary_table"]}


def _significance_map() -> dict[tuple[str, str], dict[str, Any]]:
    tests = _load_json(SIGNIFICANCE_TESTS)
    return {(row["scope"], row["metric"]): row for row in tests["tests"]}


def _style_metric_axis(ax: plt.Axes, title: str, ylim: float) -> None:
    ax.set_title(title, fontweight="bold", pad=10)
    ax.set_ylim(0, ylim)
    ax.set_ylabel("Score")
    ax.grid(axis="y", color=GRID_COLOR, linewidth=0.8, zorder=0)
    ax.spines[["top", "right"]].set_visible(False)


def build_main_results() -> tuple[list[Path], list[Path], list[str]]:
    rows = _method_rows()
    hybrid = rows["hybrid_rrf"]
    v1 = rows["repocontext_v1"]
    significance = _significance_map()

    panels = [
        (
            "File-level (n = 90)",
            "file",
            ["FileMRR@5", "FileHit@5", "FileRecall@5"],
            ["MRR@5", "Hit@5", "Recall@5"],
        ),
        (
            "Complete-symbol (n = 66)",
            "symbol_complete",
            ["SymbolMRR@5", "SymbolHit@5", "SymbolRecall@5"],
            ["MRR@5", "Hit@5", "Recall@5"],
        ),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(14.4, 5.9), sharey=True)
    width = 0.34

    for ax, (title, scope, metrics, labels) in zip(axes, panels):
        x = np.arange(len(metrics))
        hybrid_values = [hybrid[metric] for metric in metrics]
        v1_values = [v1[metric] for metric in metrics]
        bars_h = ax.bar(
            x - width / 2,
            hybrid_values,
            width,
            label="Hybrid RRF",
            color=HYBRID_COLOR,
            zorder=3,
        )
        bars_v = ax.bar(
            x + width / 2,
            v1_values,
            width,
            label="RepoContext-v1",
            color=V1_COLOR,
            zorder=3,
        )
        ax.bar_label(bars_h, labels=[f"{value:.3f}" for value in hybrid_values], padding=3, fontsize=8.5)
        ax.bar_label(bars_v, labels=[f"{value:.3f}" for value in v1_values], padding=3, fontsize=8.5)
        for index, metric in enumerate(metrics):
            delta = v1[metric] - hybrid[metric]
            if metric.endswith("MRR@5"):
                delta_text = f"+{delta:.4f}"
            else:
                delta_text = f"+{delta * 100:.2f} pp"
            significant = significance[(scope, metric)]["significant_at_alpha_0_05"]
            marker = "*" if significant else "ns"
            y = max(hybrid[metric], v1[metric]) + 0.095
            ax.text(
                index,
                y,
                f"{delta_text}  {marker}",
                ha="center",
                va="bottom",
                fontsize=9,
                fontweight="bold" if significant else "normal",
                color=ACCENT_COLOR if significant else "#53616B",
            )
        ax.set_xticks(x, labels)
        _style_metric_axis(ax, title, 0.96)

    axes[0].legend(loc="upper left", ncol=2)
    fig.suptitle(
        "Locked repo-disjoint Test90 performance",
        fontsize=15,
        fontweight="bold",
        y=0.99,
    )
    fig.text(
        0.5,
        0.015,
        "* Holm-adjusted p < 0.05    |    ns = not significant after Holm correction",
        ha="center",
        fontsize=9,
        color="#495760",
    )
    fig.subplots_adjust(left=0.07, right=0.985, top=0.86, bottom=0.14, wspace=0.12)

    outputs = _save_figure(fig, "fig2_test90_main_results")
    metrics_used = [metric for _, _, metrics, _ in panels for metric in metrics]
    return outputs, [METHOD_SUMMARY, SIGNIFICANCE_TESTS], metrics_used


def build_dev_test_generalization() -> tuple[list[Path], list[Path], list[str]]:
    generalization = _load_json(GENERALIZATION_SUMMARY)
    if generalization["pooling_performed"]:
        raise RuntimeError("Dev and Test must remain separate")
    by_split = {
        split: {
            (row["scope"], row["metric"]): row["absolute_difference"]
            for row in generalization[split]["comparisons"]
        }
        for split in ("dev", "test")
    }
    panels = [
        (
            "File metrics",
            "file",
            ["FileMRR@5", "FileHit@5", "FileRecall@5"],
            ["MRR@5", "Hit@5", "Recall@5"],
        ),
        (
            "Complete-symbol metrics",
            "symbol_complete",
            ["SymbolMRR@5", "SymbolHit@5", "SymbolRecall@5"],
            ["MRR@5", "Hit@5", "Recall@5"],
        ),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(14.4, 5.8), sharey=True)
    width = 0.34
    max_delta = max(value for split in by_split.values() for value in split.values())
    ylim = max_delta * 1.32

    for ax, (title, scope, metrics, labels) in zip(axes, panels):
        x = np.arange(len(metrics))
        dev_values = [by_split["dev"][(scope, metric)] for metric in metrics]
        test_values = [by_split["test"][(scope, metric)] for metric in metrics]
        bars_dev = ax.bar(
            x - width / 2,
            dev_values,
            width,
            label="Dev30 delta",
            color=DEV_COLOR,
            zorder=3,
        )
        bars_test = ax.bar(
            x + width / 2,
            test_values,
            width,
            label="Test90 delta",
            color=TEST_COLOR,
            zorder=3,
        )
        ax.bar_label(bars_dev, labels=[f"+{value:.3f}" for value in dev_values], padding=3, fontsize=9)
        ax.bar_label(bars_test, labels=[f"+{value:.3f}" for value in test_values], padding=3, fontsize=9)
        ax.set_xticks(x, labels)
        ax.axhline(0, color="#606B72", linewidth=1.0)
        _style_metric_axis(ax, title, ylim)
        ax.set_ylabel("RepoContext-v1 minus Hybrid RRF")

    axes[0].legend(loc="upper left", ncol=2)
    fig.suptitle(
        "Dev-to-Test effect persistence",
        fontsize=15,
        fontweight="bold",
        y=0.99,
    )
    fig.text(
        0.5,
        0.015,
        "Positive values favor RepoContext-v1. Dev30 and Test90 are reported separately and are not pooled.",
        ha="center",
        fontsize=9,
        color="#495760",
    )
    fig.subplots_adjust(left=0.075, right=0.985, top=0.86, bottom=0.14, wspace=0.12)

    outputs = _save_figure(fig, "fig3_dev_test_generalization")
    metrics_used = [metric for _, _, metrics, _ in panels for metric in metrics]
    return outputs, [GENERALIZATION_SUMMARY], metrics_used


def build_repository_robustness() -> tuple[list[Path], list[Path], list[str]]:
    data = _load_json(REPOSITORY_SLICES)
    if not data["descriptive_only"]:
        raise RuntimeError("Repository slices must remain descriptive")

    rows: list[dict[str, Any]] = []
    for repo, values in data["repositories"].items():
        hybrid = values["methods"]["hybrid_rrf"]["file"]["FileMRR@5"]
        v1 = values["methods"]["repocontext_v1"]["file"]["FileMRR@5"]
        rows.append(
            {
                "repo": repo,
                "n": values["task_count"],
                "small_n": values["small_n"],
                "hybrid": hybrid,
                "v1": v1,
                "delta": v1 - hybrid,
            }
        )
    rows.sort(key=lambda row: (-row["delta"], row["repo"]))

    fig, ax = plt.subplots(figsize=(12.5, 7.1))
    y = np.arange(len(rows))
    hybrid_values = [row["hybrid"] for row in rows]
    v1_values = [row["v1"] for row in rows]

    for index, row in enumerate(rows):
        ax.plot(
            [row["hybrid"], row["v1"]],
            [index, index],
            color="#AAB5BC",
            linewidth=2.2,
            zorder=1,
        )
    ax.scatter(
        hybrid_values,
        y,
        s=68,
        color=HYBRID_COLOR,
        label="Hybrid RRF",
        zorder=3,
    )
    ax.scatter(
        v1_values,
        y,
        s=76,
        marker="D",
        color=V1_COLOR,
        label="RepoContext-v1",
        zorder=4,
    )

    labels = []
    for row in rows:
        small_n = "; small n" if row["small_n"] else ""
        labels.append(f"{row['repo']}  (n={row['n']}{small_n})")
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set_xlim(0, 1.02)
    ax.set_xlabel("File MRR@5")
    ax.set_title(
        "Repository-level Test90 robustness",
        fontsize=15,
        fontweight="bold",
        pad=14,
    )
    ax.grid(axis="x", color=GRID_COLOR, linewidth=0.8, zorder=0)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.legend(loc="lower right")
    for index, row in enumerate(rows):
        x_text = min(max(row["hybrid"], row["v1"]) + 0.025, 0.97)
        ax.text(
            x_text,
            index,
            f"Delta {row['delta']:+.3f}",
            va="center",
            fontsize=8.6,
            color="#4D5961",
        )
    fig.text(
        0.5,
        0.015,
        "Sorted by V1-minus-Hybrid delta. Repository slices are descriptive only; no slice-level tests are reported.",
        ha="center",
        fontsize=9,
        color="#495760",
    )
    fig.subplots_adjust(left=0.29, right=0.975, top=0.91, bottom=0.11)

    outputs = _save_figure(fig, "fig4_repository_robustness")
    return outputs, [REPOSITORY_SLICES], ["FileMRR@5", "task_count"]


def _figure_record(
    figure_id: str,
    outputs: list[Path],
    sources: list[Path],
    metrics: list[str],
) -> dict[str, Any]:
    return {
        "figure_id": figure_id,
        "generation_script": SCRIPT_PATH,
        "metrics_used": metrics,
        "output_paths": [_relative(path) for path in outputs],
        "output_sha256": {_relative(path): _sha256(path) for path in outputs},
        "retrieval_rerun": False,
        "source_artifacts": [
            {"path": _relative(path), "sha256": _sha256(path)} for path in sources
        ],
    }


def main() -> int:
    _validate_frozen_inputs()
    builders = [
        ("fig1_method_overview", build_method_overview),
        ("fig2_test90_main_results", build_main_results),
        ("fig3_dev_test_generalization", build_dev_test_generalization),
        ("fig4_repository_robustness", build_repository_robustness),
    ]
    records = []
    for figure_id, builder in builders:
        outputs, sources, metrics = builder()
        records.append(_figure_record(figure_id, outputs, sources, metrics))
        print(f"generated {figure_id}: {', '.join(_relative(path) for path in outputs)}")

    manifest = {
        "dataset_modified": False,
        "figures": records,
        "final_method_fingerprint": FINAL_METHOD_FINGERPRINT,
        "generation_script": SCRIPT_PATH,
        "gold_modified": False,
        "method_modified": False,
        "new_hypotheses_tested": False,
        "phase": "9B",
        "retrieval_rerun": False,
        "schema_version": "1.0",
        "source_phase8b_status": "official_test90_evaluation_complete",
        "source_phase8c_status": "final_statistical_analysis_complete",
        "test_ranking_regenerated": False,
    }
    manifest_path = RELEASE_DIR / "figure_sources.json"
    _write_json(manifest_path, manifest)
    print(f"wrote provenance: {_relative(manifest_path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
