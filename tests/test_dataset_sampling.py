from __future__ import annotations

from pathlib import Path

from repo_context.dataset.sampling import (
    MAX_TASKS_PER_REPO,
    deterministic_round_robin_select,
    propose_repo_disjoint_split,
    selection_algorithm_description,
)

ROOT = Path(__file__).resolve().parents[1]


def test_deterministic_repo_round_robin_order():
    candidates = _candidates({"alpha/repo": 2, "beta/repo": 2, "gamma/repo": 2})

    selected = deterministic_round_robin_select(
        candidates, target=5, acceptable_range=(0, 150), min_repositories=1
    ).selected

    assert [item["repo"] for item in selected] == [
        "alpha/repo",
        "beta/repo",
        "gamma/repo",
        "alpha/repo",
        "beta/repo",
    ]
    assert [item["round_robin_round"] for item in selected] == [1, 1, 1, 2, 2]


def test_selection_obeys_max_15_tasks_per_repo():
    candidates = _candidates({"alpha/repo": 30, "beta/repo": 30})

    result = deterministic_round_robin_select(
        candidates, target=60, acceptable_range=(0, 150), min_repositories=1
    )

    counts = _repo_counts(result.selected)
    assert counts["alpha/repo"] == MAX_TASKS_PER_REPO
    assert counts["beta/repo"] == MAX_TASKS_PER_REPO
    assert result.max_achievable_under_cap == 30


def test_repeated_selection_produces_identical_instance_ids():
    candidates = _candidates({"alpha/repo": 4, "beta/repo": 4, "gamma/repo": 4})

    first = deterministic_round_robin_select(candidates, target=9, acceptable_range=(0, 150), min_repositories=1)
    second = deterministic_round_robin_select(candidates, target=9, acceptable_range=(0, 150), min_repositories=1)

    assert [item["instance_id"] for item in first.selected] == [
        item["instance_id"] for item in second.selected
    ]


def test_source_order_permutation_does_not_change_selected_order():
    candidates = _candidates({"alpha/repo": 3, "beta/repo": 3, "gamma/repo": 3})

    first = deterministic_round_robin_select(candidates, target=7, acceptable_range=(0, 150), min_repositories=1)
    second = deterministic_round_robin_select(
        list(reversed(candidates)), target=7, acceptable_range=(0, 150), min_repositories=1
    )

    assert [item["instance_id"] for item in first.selected] == [
        item["instance_id"] for item in second.selected
    ]


def test_proposed_split_is_repository_disjoint():
    selected = deterministic_round_robin_select(
        _candidates({f"repo/{idx:02d}": 10 for idx in range(12)}),
        target=120,
        acceptable_range=(100, 150),
        min_repositories=8,
    ).selected

    split = propose_repo_disjoint_split(selected, dev_target=30, test_target=90)

    assert split.ok
    assert len(split.dev_tasks) == 30
    assert len(split.test_tasks) == 90
    assert not (set(split.dev_repositories) & set(split.test_repositories))


def test_no_repo_appears_in_both_dev_and_test_dict():
    selected = deterministic_round_robin_select(
        _candidates({f"repo/{idx:02d}": 10 for idx in range(10)}),
        target=100,
        acceptable_range=(100, 150),
        min_repositories=8,
    ).selected

    split_dict = propose_repo_disjoint_split(selected, dev_target=30, test_target=70).to_dict()

    assert split_dict["dev_test_repository_intersection"] == []


def test_target_count_behavior_stops_at_requested_target():
    result = deterministic_round_robin_select(
        _candidates({"alpha/repo": 10, "beta/repo": 10, "gamma/repo": 10}),
        target=7,
        acceptable_range=(0, 150),
        min_repositories=1,
    )

    assert len(result.selected) == 7
    assert result.ok


def test_insufficient_eligible_tasks_reports_blocker_without_relaxing_cap():
    result = deterministic_round_robin_select(
        _candidates({"alpha/repo": 20, "beta/repo": 20}),
        target=120,
        acceptable_range=(100, 150),
        min_repositories=8,
    )

    assert not result.ok
    assert any("eligible_tasks_below_minimum" in blocker for blocker in result.blockers)
    assert any("selected_repositories_below_minimum" in blocker for blocker in result.blockers)
    assert result.max_tasks_per_repo == MAX_TASKS_PER_REPO
    assert result.max_achievable_under_cap == 30


def test_selection_provenance_reconstructs_selected_order():
    result = deterministic_round_robin_select(
        _candidates({"alpha/repo": 2, "beta/repo": 2}),
        target=4,
        acceptable_range=(0, 150),
        min_repositories=1,
    )

    assert [item["selection_index"] for item in result.selected] == [1, 2, 3, 4]
    assert [(item["repository_rank"], item["within_repo_order"], item["round_robin_round"]) for item in result.selected] == [
        (1, 1, 1),
        (2, 1, 1),
        (1, 2, 2),
        (2, 2, 2),
    ]


def test_sampling_module_does_not_depend_on_retrieval_outputs():
    content = (ROOT / "repo_context" / "dataset" / "sampling.py").read_text(encoding="utf-8")

    for forbidden in (
        "RandomRetriever",
        "PathRetriever",
        "BM25Retriever",
        "DenseRetriever",
        "HybridRetriever",
        "StructureAwareRetriever",
        "eval_baselines",
        "eval_dense",
        "eval_hybrid",
    ):
        assert forbidden not in content
    assert "retrieval_independence" in selection_algorithm_description()


def _candidates(counts: dict[str, int]) -> list[dict]:
    rows: list[dict] = []
    for repo, count in counts.items():
        for index in range(1, count + 1):
            rows.append(
                {
                    "eligible": True,
                    "source_index": len(rows) + 1,
                    "instance_id": f"{repo.replace('/', '__')}-{index:04d}",
                    "repo": repo,
                    "base_commit": f"commit-{index}",
                    "symbol_gold_status": "complete" if index % 2 else "partial",
                    "gold_file_count": 1,
                    "gold_symbol_count": 1 if index % 2 else 0,
                    "difficulty": {
                        "explicit_file": index % 2 == 0,
                        "explicit_symbol": index % 3 == 0,
                        "multi_file": index % 5 == 0,
                        "level": None,
                    },
                }
            )
    return rows


def _repo_counts(selected: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in selected:
        counts[item["repo"]] = counts.get(item["repo"], 0) + 1
    return counts
