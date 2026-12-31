from __future__ import annotations

from collections.abc import Sequence
from math import log2
from typing import TypedDict


class EvidenceSpan(TypedDict):
    path: str
    start_line: int
    end_line: int


class MetricResult(TypedDict):
    value: float | None
    numerator: float
    denominator: int
    sample_count: int


def overlaps(left: EvidenceSpan, right: EvidenceSpan) -> bool:
    return (
        left["path"] == right["path"]
        and left["start_line"] <= right["end_line"]
        and right["start_line"] <= left["end_line"]
    )


def relevant(span: EvidenceSpan, evidence: Sequence[EvidenceSpan]) -> bool:
    return any(overlaps(span, expected) for expected in evidence)


def recall_at_k(
    evidence: Sequence[EvidenceSpan],
    retrieved: Sequence[EvidenceSpan],
    k: int,
) -> float | None:
    if not evidence:
        return None
    found = sum(
        1
        for expected in evidence
        if any(overlaps(expected, hit) for hit in retrieved[:k])
    )
    return found / len(evidence)


def precision_at_k(
    evidence: Sequence[EvidenceSpan],
    retrieved: Sequence[EvidenceSpan],
    k: int,
) -> float | None:
    if k < 1:
        raise ValueError("k must be positive")
    if not evidence:
        return None
    found = sum(1 for hit in retrieved[:k] if relevant(hit, evidence))
    return found / k


def reciprocal_rank(
    evidence: Sequence[EvidenceSpan],
    retrieved: Sequence[EvidenceSpan],
) -> float | None:
    if not evidence:
        return None
    for rank, hit in enumerate(retrieved, start=1):
        if relevant(hit, evidence):
            return 1 / rank
    return 0.0


def ndcg_at_k(
    evidence: Sequence[EvidenceSpan],
    retrieved: Sequence[EvidenceSpan],
    k: int,
) -> float | None:
    if not evidence:
        return None
    top_hits = retrieved[:k]
    dcg = sum(
        (1 / log2(rank + 1))
        for rank, hit in enumerate(top_hits, start=1)
        if relevant(hit, evidence)
    )
    ideal_relevant = min(len(evidence), k)
    ideal_dcg = sum(1 / log2(rank + 1) for rank in range(1, ideal_relevant + 1))
    return dcg / ideal_dcg if ideal_dcg else 0.0


def mean_metric(values: Sequence[float | None]) -> MetricResult:
    present = [value for value in values if value is not None]
    total = sum(present)
    count = len(present)
    return {
        "value": total / count if count else None,
        "numerator": total,
        "denominator": count,
        "sample_count": count,
    }


def ratio_metric(numerator: int, denominator: int) -> MetricResult:
    return {
        "value": numerator / denominator if denominator else None,
        "numerator": float(numerator),
        "denominator": denominator,
        "sample_count": denominator,
    }
