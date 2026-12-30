from __future__ import annotations

from math import log2

import pytest

from eval.metrics.retrieval import (
    EvidenceSpan,
    mean_metric,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)


def test_recall_mrr_and_ndcg_use_path_and_overlapping_line_ranges() -> None:
    evidence: list[EvidenceSpan] = [
        {"path": "a.py", "start_line": 1, "end_line": 5},
        {"path": "b.py", "start_line": 2, "end_line": 4},
    ]
    retrieved: list[EvidenceSpan] = [
        {"path": "c.py", "start_line": 1, "end_line": 4},
        {"path": "a.py", "start_line": 4, "end_line": 7},
        {"path": "b.py", "start_line": 3, "end_line": 3},
    ]
    assert recall_at_k(evidence, retrieved, 2) == 0.5
    assert recall_at_k(evidence, retrieved, 3) == 1.0
    assert reciprocal_rank(evidence, retrieved) == 0.5
    expected_ndcg = (1 / log2(3) + 1 / log2(4)) / (1 + 1 / log2(3))
    assert ndcg_at_k(evidence, retrieved, 3) == pytest.approx(expected_ndcg)


def test_metrics_handle_unanswerable_questions_and_empty_samples() -> None:
    assert recall_at_k([], [], 10) is None
    assert reciprocal_rank([], []) is None
    assert ndcg_at_k([], [], 10) is None
    assert mean_metric([]) == {
        "value": None,
        "numerator": 0,
        "denominator": 0,
        "sample_count": 0,
    }


def test_line_ranges_must_overlap_for_relevance() -> None:
    evidence: list[EvidenceSpan] = [{"path": "a.py", "start_line": 10, "end_line": 12}]
    retrieved: list[EvidenceSpan] = [{"path": "a.py", "start_line": 1, "end_line": 4}]
    assert recall_at_k(evidence, retrieved, 10) == 0.0
