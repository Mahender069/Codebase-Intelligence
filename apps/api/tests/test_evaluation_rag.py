from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import Settings
from app.providers.gemini import GenerationResult
from app.services import evaluation_rag
from app.services.evaluation_rag import (
    FixtureChunk,
    FixtureIndex,
    dense_search,
    estimate_cost,
)


def _chunk(chunk_id: str, path: str, vector: tuple[float, ...]) -> FixtureChunk:
    return FixtureChunk(
        id=chunk_id,
        path=path,
        start_line=1,
        end_line=3,
        content=f"File: {path}\nLines: 1-3\nsource",
        vector=vector,
    )


def test_dense_search_ranks_by_cosine_and_breaks_ties_stably() -> None:
    chunks = (
        _chunk("b", "b.py", (1.0, 0.0)),
        _chunk("a", "a.py", (1.0, 0.0)),
        _chunk("c", "c.py", (0.0, 1.0)),
    )
    results = dense_search([1.0, 0.0], chunks, 2)
    assert [chunk.id for chunk, _score in results] == ["a", "b"]
    assert [score for _chunk_record, score in results] == [1.0, 1.0]


def test_dense_search_rejects_cross_dimension_vectors() -> None:
    chunks = (_chunk("a", "a.py", (1.0,)),)
    with pytest.raises(ValueError, match="different dimensions"):
        dense_search([1.0, 0.0], chunks, 1)


def test_zero_query_vector_has_no_matches() -> None:
    assert dense_search([0.0, 0.0], (_chunk("a", "a.py", (1.0, 0.0)),), 1) == []


def test_fixture_chunking_records_real_source_line_bounds(tmp_path: Path) -> None:
    source = tmp_path / "module.py"
    source.write_text("\n".join(f"line_{line}" for line in range(1, 100)), encoding="utf-8")
    chunks = evaluation_rag._read_fixture(tmp_path)
    assert [(chunk.start_line, chunk.end_line) for chunk in chunks] == [(1, 80), (69, 99)]
    assert "line_1" in chunks[0].content
    assert "line_99" in chunks[1].content


def test_cost_is_unavailable_without_actual_usage_or_configured_rates() -> None:
    no_rates = Settings(gemini_api_key="not-used")
    assert (
        estimate_cost(
            no_rates,
            embedding_tokens=20,
            input_tokens=30,
            output_tokens=10,
        )
        is None
    )
    configured = Settings(
        gemini_api_key="not-used",
        mistral_embedding_cost_per_million_usd=1.0,
        gemini_input_cost_per_million_usd=2.0,
        gemini_output_cost_per_million_usd=3.0,
    )
    assert estimate_cost(
        configured,
        embedding_tokens=20,
        input_tokens=30,
        output_tokens=10,
    ) == pytest.approx((20 + 60 + 30) / 1_000_000)
    assert (
        estimate_cost(
            configured,
            embedding_tokens=None,
            input_tokens=30,
            output_tokens=10,
        )
        is None
    )


@pytest.mark.asyncio
async def test_query_rejects_an_unindexed_fixture() -> None:
    previous = evaluation_rag._index
    evaluation_rag._index = None
    try:
        with pytest.raises(evaluation_rag.FixtureNotIndexedError):
            await evaluation_rag.answer_fixture_question("question")
    finally:
        evaluation_rag._index = previous


class FakeProvider:
    embedding_model = "test-embedding-model"
    generation_model = "test-generation-model"

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        max_output_tokens: int = 768,
    ) -> GenerationResult:
        del system_instruction, prompt, max_output_tokens
        return GenerationResult(
            text='{"correctness_score":4,"claim_assessments":[{"claim":"fact","supported":true}]}',
            first_token_ms=12.0,
            input_tokens=15,
            output_tokens=9,
        )


class CitationProvider:
    embedding_model = "test-embedding-model"
    embedding_dimensions = 2
    generation_model = "test-generation-model"

    def __init__(self, citation_id: str) -> None:
        self.citation_id = citation_id
        self.prompt = ""

    async def embed_texts(self, texts: list[str]):
        assert texts
        return [[1.0, 0.0]], 3

    async def generate_json_stream(
        self,
        *,
        system_instruction: str,
        prompt: str,
        max_output_tokens: int = 768,
    ) -> GenerationResult:
        del system_instruction, max_output_tokens
        self.prompt = prompt
        return GenerationResult(
            text=f'{{"answer":"Answer","source_ids":["{self.citation_id}"]}}',
            first_token_ms=12.0,
            input_tokens=15,
            output_tokens=9,
        )


@pytest.mark.asyncio
async def test_citations_are_limited_to_evidence_sent_to_generation(monkeypatch) -> None:
    chunks = tuple(_chunk(f"chunk-{index}", f"{index:02}.py", (1.0, 0.0)) for index in range(11))
    index = FixtureIndex(
        chunks=chunks,
        model="test-embedding-model",
        dimensions=2,
        embedding_tokens=22,
        elapsed_ms=1.0,
    )
    provider = CitationProvider("chunk-05")
    monkeypatch.setattr(evaluation_rag, "_index", index)
    monkeypatch.setattr(evaluation_rag, "fixture_embedding_provider", lambda: provider)
    monkeypatch.setattr(evaluation_rag, "fixture_generation_provider", lambda: provider)

    result = await evaluation_rag.answer_fixture_question("question")

    assert len(result.retrieved_chunks) == 10
    assert "[chunk-4]" in provider.prompt
    assert "[chunk-5]" not in provider.prompt
    assert result.citations == ()


@pytest.mark.asyncio
async def test_independent_judge_uses_reference_and_evidence() -> None:
    from eval.dataset import EvaluationCase
    from eval.judge import GeminiAnswerJudge

    case = EvaluationCase(
        id="judge-1",
        repo="fixture-codebase",
        question="What value is configured?",
        type="direct_lookup",
        reference_answer="The configured value is 12.",
        evidence=({"path": "app/config.py", "start_line": 3, "end_line": 3},),
        answerable=True,
    )
    judge = GeminiAnswerJudge(Settings(gemini_api_key="not-used"), provider=FakeProvider())
    result = await judge.evaluate(
        case,
        "The configured value is 12.",
        [{"path": "app/config.py", "start_line": 3, "end_line": 3, "content": "value = 12"}],
    )
    assert result.correctness_score == 1.0
    assert result.claim_assessments == (True,)
    assert result.model == "test-generation-model"
    assert result.input_tokens == 15
    assert result.output_tokens == 9
