from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.dataset import DatasetValidationError, load_dataset

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "codebase"
DATASET = ROOT / "datasets" / "starter.jsonl"


def test_starter_dataset_validates_with_documented_distribution() -> None:
    cases = load_dataset(DATASET, FIXTURE)
    assert len(cases) == 40
    assert sum(not case.answerable for case in cases) == 10
    assert sum(case.type == "multi_hop" for case in cases) == 6
    assert all(not case.evidence for case in cases if not case.answerable)


def test_evidence_paths_are_not_in_question_text() -> None:
    cases = load_dataset(DATASET, FIXTURE)
    assert all(
        span["path"].casefold() not in case.question.casefold()
        for case in cases
        for span in case.evidence
    )


def test_invalid_line_range_is_rejected(tmp_path: Path) -> None:
    source = json.loads(DATASET.read_text(encoding="utf-8").splitlines()[0])
    source["evidence"][0]["end_line"] = 999
    dataset = tmp_path / "invalid.jsonl"
    dataset.write_text(json.dumps(source) + "\n", encoding="utf-8")
    with pytest.raises(DatasetValidationError, match="range exceeds"):
        load_dataset(dataset, FIXTURE)


def test_question_path_leakage_is_rejected(tmp_path: Path) -> None:
    source = json.loads(DATASET.read_text(encoding="utf-8").splitlines()[0])
    source["question"] = "What is in app/config.py?"
    dataset = tmp_path / "leaked.jsonl"
    dataset.write_text(json.dumps(source) + "\n", encoding="utf-8")
    with pytest.raises(DatasetValidationError, match="leaks evidence path"):
        load_dataset(dataset, FIXTURE)
