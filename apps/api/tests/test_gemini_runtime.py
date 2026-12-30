from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

import pytest

from app.agent.gemini_runtime import (
    MAX_EVIDENCE_CHARS,
    GeminiAgentRuntime,
    build_agent_runtime,
)
from app.agent.prompts import ANSWER_RULE, GRADING_RULE, PLANNING_RULE, VERIFICATION_RULE
from app.agent.types import AgentEvidence, MemoryMessage
from app.core.config import Settings, settings
from app.providers.gemini import GeminiProviderError, GenerationResult


@dataclass
class ProviderCall:
    system_instruction: str
    prompt: str
    max_output_tokens: int


class FakeGeminiProvider:
    def __init__(self, replies: Sequence[GenerationResult]) -> None:
        self._replies = list(replies)
        self.calls: list[ProviderCall] = []
        self.generation_model = "gemini-test"

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        max_output_tokens: int,
    ) -> GenerationResult:
        self.calls.append(
            ProviderCall(
                system_instruction=system_instruction,
                prompt=prompt,
                max_output_tokens=max_output_tokens,
            )
        )
        if not self._replies:
            raise AssertionError("Unexpected Gemini call")
        return self._replies.pop(0)


def reply(
    text: object,
    *,
    input_tokens: int | None = 10,
    output_tokens: int | None = 5,
) -> GenerationResult:
    if not isinstance(text, str):
        text = json.dumps(text)
    return GenerationResult(
        text=text,
        first_token_ms=12.0,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def evidence() -> AgentEvidence:
    return AgentEvidence(
        evidence_id="evidence-1",
        source_type="file",
        title="Auth database connection",
        content="mongoose.connect(process.env.MONGODB_URI)",
        path="server/auth-service/src/database/connectToDb.js",
        start_line=1,
        end_line=8,
    )


def runtime_with(provider: FakeGeminiProvider, **config_updates: object) -> GeminiAgentRuntime:
    config = settings.model_copy(
        update={
            "gemini_api_key": "test-key",
            "gemini_input_cost_per_million_usd": None,
            "gemini_output_cost_per_million_usd": None,
            **config_updates,
        }
    )
    return GeminiAgentRuntime(provider, config=config)


async def test_plan_sends_bounded_context_and_parses_tool_call() -> None:
    provider = FakeGeminiProvider(
        [
            reply(
                {
                    "call": {
                        "tool": "search_code",
                        "query": "mongoose connect",
                        "limit": 5,
                    }
                }
            )
        ]
    )
    runtime = runtime_with(provider)

    plan = await runtime.plan(
        system_instruction=PLANNING_RULE,
        question="How does the auth service connect to MongoDB?",
        memory=[MemoryMessage(role="user", content="We are reviewing the auth service.")],
        evidence=[],
        tool_history=['{"tool":"find_symbol","name":"connectToDb"}'],
    )

    assert plan.call is not None
    assert plan.call.tool == "search_code"
    assert plan.call.query == "mongoose connect"
    assert provider.calls[0].system_instruction == PLANNING_RULE
    assert provider.calls[0].max_output_tokens == 512
    prompt = provider.calls[0].prompt
    assert "How does the auth service connect to MongoDB?" in prompt
    assert "We are reviewing the auth service." in prompt
    assert "find_symbol" in prompt
    assert '"call": <call object or null>' in prompt


async def test_plan_accepts_bare_tool_object_and_null_call() -> None:
    bare = FakeGeminiProvider([reply({"tool": "find_symbol", "name": "connectToDb"})])
    plan = await runtime_with(bare).plan(
        system_instruction=PLANNING_RULE,
        question="Where is connectToDb?",
        memory=[],
        evidence=[],
        tool_history=[],
    )
    assert plan.call is not None and plan.call.tool == "find_symbol"

    empty = FakeGeminiProvider([reply({"call": None})])
    plan = await runtime_with(empty).plan(
        system_instruction=PLANNING_RULE,
        question="Enough evidence?",
        memory=[],
        evidence=[evidence()],
        tool_history=[],
    )
    assert plan.call is None


async def test_grade_answer_and_verify_parse_structured_output() -> None:
    provider = FakeGeminiProvider(
        [
            reply({"sufficient": True, "reason": "Directly answered"}),
            reply({"answer": "It uses Mongoose.", "citation_ids": ["evidence-1"]}),
            reply({"valid": True, "reason": "Grounded"}),
        ]
    )
    runtime = runtime_with(provider)

    grade = await runtime.grade(
        system_instruction=GRADING_RULE,
        question="Which database library is used?",
        evidence=[evidence()],
    )
    draft = await runtime.answer(
        system_instruction=ANSWER_RULE,
        question="Which database library is used?",
        memory=[],
        evidence=[evidence()],
        repair_feedback="Cite evidence-1",
    )
    verification = await runtime.verify(
        system_instruction=VERIFICATION_RULE,
        question="Which database library is used?",
        answer=draft.answer,
        evidence=[evidence()],
    )

    assert grade.sufficient is True
    assert draft.citation_ids == ["evidence-1"]
    assert verification.valid is True
    assert "Cite evidence-1" in provider.calls[1].prompt
    assert "It uses Mongoose." in provider.calls[2].prompt
    assert provider.calls[1].max_output_tokens == 2_048
    assert provider.calls[2].max_output_tokens == 384


async def test_invalid_json_retries_with_correction_then_succeeds() -> None:
    provider = FakeGeminiProvider(
        [
            reply("I think you should search the code."),
            reply('```json\n{"call": {"tool": "search_code", "query": "mongoose"}}\n```'),
        ]
    )
    runtime = runtime_with(provider)

    plan = await runtime.plan(
        system_instruction=PLANNING_RULE,
        question="Find Mongoose usage",
        memory=[],
        evidence=[],
        tool_history=[],
    )

    assert plan.call is not None and plan.call.tool == "search_code"
    assert len(provider.calls) == 2
    assert "previous response was not valid JSON" in provider.calls[1].prompt


async def test_invalid_json_twice_raises_sanitized_error() -> None:
    provider = FakeGeminiProvider([reply("not json"), reply("still not json")])
    runtime = runtime_with(provider)

    with pytest.raises(GeminiProviderError, match="invalid tool plan JSON"):
        await runtime.plan(
            system_instruction=PLANNING_RULE,
            question="Find Mongoose usage",
            memory=[],
            evidence=[],
            tool_history=[],
        )
    assert len(provider.calls) == 2


async def test_invalid_structured_shape_raises_without_retry() -> None:
    provider = FakeGeminiProvider([reply({"sufficient": "maybe"})])
    runtime = runtime_with(provider)

    with pytest.raises(GeminiProviderError, match="invalid evidence grade"):
        await runtime.grade(
            system_instruction=GRADING_RULE,
            question="Is evidence sufficient?",
            evidence=[],
        )
    assert len(provider.calls) == 1


async def test_usage_aggregates_tokens_and_cost_until_reset() -> None:
    provider = FakeGeminiProvider(
        [
            reply({"call": None}, input_tokens=10, output_tokens=5),
            reply({"sufficient": True}, input_tokens=20, output_tokens=5),
        ]
    )
    runtime = runtime_with(
        provider,
        gemini_input_cost_per_million_usd=1.0,
        gemini_output_cost_per_million_usd=2.0,
    )

    assert runtime.usage_snapshot() is None
    await runtime.plan(
        system_instruction=PLANNING_RULE,
        question="Question",
        memory=[],
        evidence=[],
        tool_history=[],
    )
    await runtime.grade(
        system_instruction=GRADING_RULE,
        question="Question",
        evidence=[],
    )

    usage = runtime.usage_snapshot()
    assert usage is not None
    assert usage.provider == "gemini"
    assert usage.model == "gemini-test"
    assert usage.input_tokens == 30
    assert usage.output_tokens == 10
    assert usage.cost_usd == pytest.approx((30 * 1.0 + 10 * 2.0) / 1_000_000)

    runtime.begin_usage()
    assert runtime.usage_snapshot() is None


async def test_usage_is_unknown_when_provider_omits_token_counts() -> None:
    provider = FakeGeminiProvider(
        [
            reply(
                {"call": None},
                input_tokens=None,
                output_tokens=None,
            )
        ]
    )
    runtime = runtime_with(provider)

    await runtime.plan(
        system_instruction=PLANNING_RULE,
        question="Question",
        memory=[],
        evidence=[],
        tool_history=[],
    )

    usage = runtime.usage_snapshot()
    assert usage is not None
    assert usage.input_tokens is None
    assert usage.output_tokens is None
    assert usage.cost_usd is None


async def test_evidence_prompt_is_bounded() -> None:
    provider = FakeGeminiProvider([reply({"call": None})])
    runtime = runtime_with(provider)
    items = [
        AgentEvidence(
            evidence_id=f"evidence-{index}",
            source_type="file",
            title=f"File {index}",
            content="x" * 8_000,
            path=f"src/file_{index}.py",
            start_line=1,
            end_line=100,
        )
        for index in range(5)
    ]

    await runtime.plan(
        system_instruction=PLANNING_RULE,
        question="Question",
        memory=[],
        evidence=items,
        tool_history=[],
    )

    prompt = provider.calls[0].prompt
    assert len(prompt) < MAX_EVIDENCE_CHARS + 3_000
    assert "evidence-0" in prompt
    assert "evidence-4" not in prompt


def test_default_gemini_generation_model_is_current() -> None:
    assert Settings.model_fields["gemini_generation_model"].default == "gemini-3-flash-preview"


def test_build_agent_runtime_requires_gemini_key_and_uses_configured_model() -> None:
    missing = settings.model_copy(update={"gemini_api_key": None})
    assert build_agent_runtime(missing) is None

    configured = settings.model_copy(
        update={
            "gemini_api_key": "test-key",
            "gemini_generation_model": "gemini-test-model",
        }
    )
    runtime = build_agent_runtime(configured)
    assert runtime is not None
    assert runtime.provider_name == "gemini"
    assert runtime.model_name == "gemini-test-model"
    assert runtime.usage_snapshot() is None
