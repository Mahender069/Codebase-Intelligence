from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from app.agent.nvidia_runtime import NvidiaAgentRuntime, build_agent_runtime
from app.agent.prompts import PLANNING_RULE
from app.agent.types import MemoryMessage
from app.core.config import Settings
from app.providers.nvidia_nim import NvidiaNimProviderError
from app.providers.types import GenerationResult


@dataclass
class FakeNvidiaProvider:
    replies: list[GenerationResult]
    generation_model: str = "nvidia-test"

    async def generate_json(self, **_: object) -> GenerationResult:
        return self.replies.pop(0)


def result(value: object) -> GenerationResult:
    return GenerationResult(
        text=value if isinstance(value, str) else json.dumps(value),
        first_token_ms=1.0,
        input_tokens=10,
        output_tokens=5,
    )


@pytest.mark.asyncio
async def test_nvidia_runtime_parses_tool_plan() -> None:
    provider = FakeNvidiaProvider(
        [result({"call": {"tool": "search_code", "query": "auth", "limit": 5}})]
    )
    runtime = NvidiaAgentRuntime(provider, config=Settings(nvidia_nim_api_key="test-key"))
    plan = await runtime.plan(
        system_instruction=PLANNING_RULE,
        question="Where is auth?",
        memory=[MemoryMessage(role="user", content="review auth")],
        evidence=[],
        tool_history=[],
    )
    assert plan.call is not None
    assert plan.call.tool == "search_code"
    assert runtime.provider_name == "nvidia-nim"


@pytest.mark.asyncio
async def test_nvidia_runtime_retries_invalid_json() -> None:
    provider = FakeNvidiaProvider([result("not json"), result({"call": None})])
    runtime = NvidiaAgentRuntime(provider, config=Settings(nvidia_nim_api_key="test-key"))
    plan = await runtime.plan(
        system_instruction=PLANNING_RULE,
        question="Enough evidence?",
        memory=[],
        evidence=[],
        tool_history=[],
    )
    assert plan.call is None


def test_build_agent_runtime_requires_nvidia_key() -> None:
    assert build_agent_runtime(Settings(nvidia_nim_api_key=None)) is None
    runtime = build_agent_runtime(Settings(nvidia_nim_api_key="test-key"))
    assert runtime is not None
    assert runtime.provider_name == "nvidia-nim"


def test_nvidia_error_is_sanitized() -> None:
    with pytest.raises(NvidiaNimProviderError, match="NVIDIA_NIM_API_KEY"):
        from app.providers.nvidia_nim import NvidiaNimProvider

        NvidiaNimProvider(Settings(nvidia_nim_api_key=None))
