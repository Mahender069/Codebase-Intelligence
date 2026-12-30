from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from eval.dataset import EvaluationCase, load_dataset
from eval.judge import JudgeResult
from eval.run import (
    BaselineBlocked,
    build_result,
    execute_cases,
    render_markdown,
)

ROOT = Path(__file__).resolve().parents[1]
CASES = load_dataset(ROOT / "datasets" / "starter.jsonl", ROOT / "fixtures" / "codebase")


class MissingRetrievalClient:
    def __init__(self) -> None:
        self.sent_questions: list[str] = []

    async def health(self) -> None:
        return None

    async def index_fixture(self) -> Mapping[str, Any]:
        return {
            "status": "indexed",
            "repository": "fixture-codebase",
            "chunk_count": 8,
            "embedding_model": "test-embedding",
            "embedding_dimensions": 768,
            "embedding_tokens": 40,
            "estimated_cost_usd": 0.001,
        }

    async def query(self, question: str, repo: str) -> Mapping[str, Any]:
        self.sent_questions.append(question)
        return {"answer": "A placeholder response.", "sources": [repo]}


class FixtureResponseClient:
    def __init__(self) -> None:
        self.cases_by_question = {case.question: case for case in CASES}
        self.sent_questions: list[str] = []

    async def health(self) -> None:
        return None

    async def index_fixture(self) -> Mapping[str, Any]:
        return {
            "status": "indexed",
            "repository": "fixture-codebase",
            "chunk_count": 8,
            "embedding_model": "test-embedding",
            "embedding_dimensions": 768,
            "embedding_tokens": 40,
            "estimated_cost_usd": 0.001,
        }

    async def query(self, question: str, repo: str) -> Mapping[str, Any]:
        self.sent_questions.append(question)
        case = self.cases_by_question[question]
        evidence = [
            {
                "id": f"chunk-{index}",
                **span,
                "content": "Fixture evidence content.",
                "score": 0.9 - index * 0.1,
            }
            for index, span in enumerate(case.evidence)
        ]
        if not evidence:
            evidence = [
                {
                    "id": "unanswerable-chunk",
                    "path": "app/config.py",
                    "start_line": 1,
                    "end_line": 1,
                    "content": "Fixture evidence content.",
                    "score": 0.9,
                }
            ]
        return {
            "answer": (
                "I don't have enough evidence to answer that."
                if not case.answerable
                else "The answer is supported by fixture evidence."
            ),
            "retrievedChunks": evidence,
            "citations": (
                [
                    {
                        key: value
                        for key, value in item.items()
                        if key not in {"id", "content", "score"}
                    }
                    for item in evidence
                ]
                if case.answerable
                else []
            ),
            "usage": {"input_tokens": 10, "output_tokens": 5, "cost_usd": 0.001},
            "first_token_ms": 20,
            "models": {
                "embedding": "test-embedding",
                "embedding_dimensions": 768,
                "generation": "test-generation",
            },
            "repo_received": repo,
        }


class FixtureJudge:
    async def evaluate(
        self,
        case: EvaluationCase,
        answer: str,
        retrieved: list[dict[str, object]],
    ) -> JudgeResult:
        assert answer
        assert retrieved or not case.answerable
        assert case.reference_answer not in answer
        return JudgeResult(
            correctness_score=0.75,
            claim_assessments=(True, False),
            model="test-judge",
            settings={"rubric": "answer-correctness-v1"},
            input_tokens=7,
            output_tokens=3,
            cost_usd=0.002,
        )


@pytest.mark.asyncio
async def test_runner_refuses_to_score_answer_without_retrieval_evidence() -> None:
    client = MissingRetrievalClient()
    with pytest.raises(BaselineBlocked, match="no retrievedChunks"):
        await execute_cases(CASES[:1], client, FixtureJudge())


@pytest.mark.asyncio
async def test_runner_only_sends_question_and_repository_identifier() -> None:
    client = MissingRetrievalClient()
    with pytest.raises(BaselineBlocked):
        await execute_cases(CASES[:1], client, FixtureJudge())
    assert client.sent_questions == [CASES[0].question]
    assert CASES[0].reference_answer not in client.sent_questions[0]
    assert all(span["path"] not in client.sent_questions[0] for span in CASES[0].evidence)


@pytest.mark.asyncio
async def test_complete_result_shape_and_metric_denominators() -> None:
    client = FixtureResponseClient()
    batch = await execute_cases(CASES, client, FixtureJudge())
    result = build_result(batch.records, batch.index)
    markdown = render_markdown(result)

    assert len(client.sent_questions) == 40
    assert result["dataset"]["answerable_count"] == 30
    assert result["dataset"]["unanswerable_count"] == 10
    assert result["metrics"]["recall_at_10"]["denominator"] == 30
    assert result["metrics"]["faithfulness"]["denominator"] == 80
    assert result["metrics"]["citation_accuracy"]["value"] == 1.0
    assert result["metrics"]["answer_correctness"]["value"] == 0.75
    assert result["metrics"]["refusal_accuracy"]["value"] == 1.0
    assert result["metrics"]["first_token_latency_ms"]["sample_count"] == 40
    assert result["metrics"]["token_usage"]["input_tokens"] == (40 * (10 + 7) + 40)
    assert result["metrics"]["estimated_cost_usd"]["total"] == pytest.approx(0.121)
    assert "| Recall@10 | 1.0000 |" in markdown
    assert result["samples"][0]["answer"]
    assert result["metrics"]["query_models"]["embedding"] == ["test-embedding"]
