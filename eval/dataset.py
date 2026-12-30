from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from eval.metrics.retrieval import EvidenceSpan

QUESTION_TYPES = {"direct_lookup", "explanation", "cross_file", "multi_hop", "unanswerable"}
REQUIRED_KEYS = {
    "id",
    "repo",
    "question",
    "type",
    "reference_answer",
    "evidence",
    "answerable",
}


@dataclass(frozen=True)
class EvaluationCase:
    id: str
    repo: str
    question: str
    type: str
    reference_answer: str
    evidence: tuple[EvidenceSpan, ...]
    answerable: bool


class DatasetValidationError(ValueError):
    """Raised when an evaluation dataset is malformed or leaks evidence into questions."""


def load_dataset(path: Path, fixture_root: Path) -> list[EvaluationCase]:
    records: list[EvaluationCase] = []
    seen_ids: set[str] = set()

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise DatasetValidationError(f"Cannot read dataset {path}: {error}") from error

    for line_number, raw in enumerate(lines, start=1):
        if not raw.strip():
            continue
        try:
            record: Any = json.loads(raw)
        except json.JSONDecodeError as error:
            raise DatasetValidationError(f"Line {line_number}: invalid JSON: {error}") from error
        case = _parse_record(record, line_number, fixture_root)
        if case.id in seen_ids:
            raise DatasetValidationError(f"Line {line_number}: duplicate id {case.id!r}")
        seen_ids.add(case.id)
        records.append(case)

    if len(records) != 40:
        raise DatasetValidationError(f"Expected 40 starter questions; found {len(records)}")
    distribution = Counter(case.type for case in records)
    unanswerable_count = sum(not case.answerable for case in records)
    multi_hop_count = distribution["multi_hop"]
    if unanswerable_count < 10:
        raise DatasetValidationError("Starter dataset must include at least 10 unanswerable cases")
    if multi_hop_count < 5:
        raise DatasetValidationError("Starter dataset must include a meaningful multi-hop subset")
    return records


def _parse_record(record: Any, line_number: int, fixture_root: Path) -> EvaluationCase:
    if not isinstance(record, dict):
        raise DatasetValidationError(f"Line {line_number}: each record must be a JSON object")
    missing = REQUIRED_KEYS - record.keys()
    if missing:
        raise DatasetValidationError(f"Line {line_number}: missing fields {sorted(missing)}")
    if not all(
        isinstance(record[key], str) and record[key].strip()
        for key in ("id", "repo", "question", "type", "reference_answer")
    ):
        raise DatasetValidationError(f"Line {line_number}: string fields must be non-empty strings")
    if record["type"] not in QUESTION_TYPES:
        raise DatasetValidationError(
            f"Line {line_number}: unknown question type {record['type']!r}"
        )
    if not isinstance(record["answerable"], bool):
        raise DatasetValidationError(f"Line {line_number}: answerable must be boolean")
    if not isinstance(record["evidence"], list):
        raise DatasetValidationError(f"Line {line_number}: evidence must be a list")
    if record["answerable"] and not record["evidence"]:
        raise DatasetValidationError(f"Line {line_number}: answerable cases need evidence")
    if not record["answerable"] and record["evidence"]:
        raise DatasetValidationError(f"Line {line_number}: unanswerable cases cannot have evidence")
    if (record["type"] == "unanswerable") != (not record["answerable"]):
        raise DatasetValidationError(f"Line {line_number}: type and answerable flag disagree")

    parsed_evidence: list[EvidenceSpan] = []
    for evidence in record["evidence"]:
        if not isinstance(evidence, dict) or set(evidence) != {"path", "start_line", "end_line"}:
            raise DatasetValidationError(
                f"Line {line_number}: evidence must contain path and line bounds"
            )
        if not isinstance(evidence["path"], str) or not evidence["path"]:
            raise DatasetValidationError(
                f"Line {line_number}: evidence path must be a non-empty string"
            )
        relative = Path(evidence["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise DatasetValidationError(
                f"Line {line_number}: evidence path must be relative and safe"
            )
        start_line = evidence["start_line"]
        end_line = evidence["end_line"]
        if (
            not isinstance(start_line, int)
            or isinstance(start_line, bool)
            or not isinstance(end_line, int)
            or isinstance(end_line, bool)
            or start_line < 1
            or end_line < start_line
        ):
            raise DatasetValidationError(f"Line {line_number}: invalid evidence line range")
        fixture_path = (fixture_root / relative).resolve()
        if fixture_root.resolve() not in fixture_path.parents:
            raise DatasetValidationError(f"Line {line_number}: evidence escapes fixture root")
        try:
            source_lines = fixture_path.read_text(encoding="utf-8").splitlines()
        except OSError as error:
            raise DatasetValidationError(
                f"Line {line_number}: evidence file {relative.as_posix()} is unavailable"
            ) from error
        if end_line > len(source_lines):
            raise DatasetValidationError(
                f"Line {line_number}: evidence range exceeds "
                f"{relative.as_posix()} ({len(source_lines)} lines)"
            )
        if relative.as_posix().casefold() in record["question"].casefold():
            raise DatasetValidationError(f"Line {line_number}: question leaks evidence path")
        parsed_evidence.append(
            {
                "path": relative.as_posix(),
                "start_line": start_line,
                "end_line": end_line,
            }
        )

    return EvaluationCase(
        id=record["id"],
        repo=record["repo"],
        question=record["question"],
        type=record["type"],
        reference_answer=record["reference_answer"],
        evidence=tuple(parsed_evidence),
        answerable=record["answerable"],
    )
