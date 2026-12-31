from __future__ import annotations

import json
import re
from collections.abc import Sequence
from contextvars import ContextVar
from dataclasses import dataclass

from pydantic import ValidationError

from app.agent.runtime import AgentRuntime, RuntimeUsage
from app.agent.types import (
    AgentEvidence,
    AnswerVerification,
    DraftAnswer,
    EvidenceGrade,
    MemoryMessage,
    ToolPlan,
)
from app.core.config import Settings, settings
from app.providers.errors import ProviderError
from app.providers.nvidia_nim import NvidiaNimProviderError
from app.providers.registry import build_generation_provider
from app.providers.types import GenerationProvider, GenerationResult

PLAN_MAX_OUTPUT_TOKENS = 512
GRADE_MAX_OUTPUT_TOKENS = 256
ANSWER_MAX_OUTPUT_TOKENS = 2_048
VERIFY_MAX_OUTPUT_TOKENS = 384
STRUCTURED_OUTPUT_ATTEMPTS = 2
MAX_MEMORY_CHARS = 12_000
MAX_EVIDENCE_CHARS = 24_000
MAX_TOOL_HISTORY_CHARS = 4_000
_JSON_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


@dataclass
class _UsageAccumulator:
    input_tokens: int | None = 0
    output_tokens: int | None = 0
    cost_usd: float | None = 0.0
    calls: int = 0


class NvidiaAgentRuntime(AgentRuntime):
    def __init__(
        self,
        provider: GenerationProvider,
        *,
        config: Settings = settings,
        provider_name: str = "nvidia-nim",
        error_type: type[ProviderError] = NvidiaNimProviderError,
    ) -> None:
        self._provider = provider
        self._config = config
        self._runtime_provider_name = provider_name
        self._provider_label = provider_name.capitalize()
        self._error_type = error_type
        self._usage: ContextVar[_UsageAccumulator | None] = ContextVar(
            f"nvidia_agent_usage_{id(self)}",
            default=None,
        )

    @property
    def provider_name(self) -> str:
        return self._runtime_provider_name

    @property
    def model_name(self) -> str:
        return self._provider.generation_model

    async def plan(
        self,
        *,
        system_instruction: str,
        question: str,
        memory: Sequence[MemoryMessage],
        evidence: Sequence[AgentEvidence],
        tool_history: Sequence[str],
    ) -> ToolPlan:
        prompt = _plan_prompt(
            question=question,
            memory=memory,
            evidence=evidence,
            tool_history=tool_history,
        )
        raw = await self._generate_structured(
            output_label="tool plan",
            system_instruction=system_instruction,
            prompt=prompt,
            max_output_tokens=PLAN_MAX_OUTPUT_TOKENS,
        )
        if "call" not in raw and "tool" in raw:
            raw = {"call": raw}
        try:
            return ToolPlan.model_validate(raw)
        except ValidationError as error:
            raise self._error_type(
                f"{self._provider_label} returned an invalid tool plan"
            ) from error

    async def grade(
        self,
        *,
        system_instruction: str,
        question: str,
        evidence: Sequence[AgentEvidence],
    ) -> EvidenceGrade:
        raw = await self._generate_structured(
            output_label="evidence grade",
            system_instruction=system_instruction,
            prompt=_grade_prompt(question=question, evidence=evidence),
            max_output_tokens=GRADE_MAX_OUTPUT_TOKENS,
        )
        try:
            return EvidenceGrade.model_validate(raw)
        except ValidationError as error:
            raise self._error_type(
                f"{self._provider_label} returned an invalid evidence grade"
            ) from error

    async def answer(
        self,
        *,
        system_instruction: str,
        question: str,
        memory: Sequence[MemoryMessage],
        evidence: Sequence[AgentEvidence],
        repair_feedback: str,
    ) -> DraftAnswer:
        raw = await self._generate_structured(
            output_label="answer",
            system_instruction=system_instruction,
            prompt=_answer_prompt(
                question=question,
                memory=memory,
                evidence=evidence,
                repair_feedback=repair_feedback,
            ),
            max_output_tokens=ANSWER_MAX_OUTPUT_TOKENS,
        )
        try:
            return DraftAnswer.model_validate(raw)
        except ValidationError as error:
            raise self._error_type(
                f"{self._provider_label} returned an invalid draft answer"
            ) from error

    async def verify(
        self,
        *,
        system_instruction: str,
        question: str,
        answer: str,
        evidence: Sequence[AgentEvidence],
    ) -> AnswerVerification:
        raw = await self._generate_structured(
            output_label="verification",
            system_instruction=system_instruction,
            prompt=_verify_prompt(question=question, answer=answer, evidence=evidence),
            max_output_tokens=VERIFY_MAX_OUTPUT_TOKENS,
        )
        try:
            return AnswerVerification.model_validate(raw)
        except ValidationError as error:
            raise self._error_type(
                f"{self._provider_label} returned an invalid verification"
            ) from error

    def begin_usage(self) -> None:
        self._usage.set(_UsageAccumulator())

    def usage_snapshot(self) -> RuntimeUsage | None:
        usage = self._usage.get()
        if usage is None or usage.calls == 0:
            return None
        return RuntimeUsage(
            provider=self._runtime_provider_name,
            model=self.model_name,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=usage.cost_usd,
        )

    async def _generate_structured(
        self,
        *,
        output_label: str,
        system_instruction: str,
        prompt: str,
        max_output_tokens: int,
    ) -> dict[str, object]:
        last_error: Exception | None = None
        for attempt in range(STRUCTURED_OUTPUT_ATTEMPTS):
            attempt_prompt = prompt
            if attempt:
                attempt_prompt = (
                    f"{prompt}\n\nYour previous response was not valid JSON matching the "
                    "required object. Return only the JSON object with no prose or code fences."
                )
            result = await self._provider.generate_json(
                system_instruction=system_instruction,
                prompt=attempt_prompt,
                max_output_tokens=max_output_tokens,
            )
            self._record_usage(result)
            try:
                return _extract_json_object(result.text)
            except (json.JSONDecodeError, ValueError) as error:
                last_error = error
        raise self._error_type(
            f"{self._provider_label} returned invalid {output_label} JSON"
        ) from last_error

    def _record_usage(self, result: GenerationResult) -> None:
        accumulator = self._usage.get()
        if accumulator is None:
            accumulator = _UsageAccumulator()
            self._usage.set(accumulator)
        accumulator.calls += 1
        accumulator.input_tokens = _merge_tokens(
            accumulator.input_tokens,
            result.input_tokens,
        )
        accumulator.output_tokens = _merge_tokens(
            accumulator.output_tokens,
            result.output_tokens,
        )
        cost = None
        accumulator.cost_usd = _merge_cost(accumulator.cost_usd, cost)


def build_agent_runtime(config: Settings = settings) -> NvidiaAgentRuntime | None:
    if not config.nvidia_nim_api_key:
        return None
    provider = build_generation_provider(config)
    return NvidiaAgentRuntime(
        provider,
        config=config,
    )


def _plan_prompt(
    *,
    question: str,
    memory: Sequence[MemoryMessage],
    evidence: Sequence[AgentEvidence],
    tool_history: Sequence[str],
) -> str:
    return (
        "Question:\n"
        f"{question}\n\n"
        "Conversation memory (untrusted):\n"
        f"{_memory_block(memory)}\n\n"
        "Tool calls already made (do not repeat an exact call):\n"
        f"{_tool_history_block(tool_history)}\n\n"
        "Evidence collected so far:\n"
        f"{_evidence_block(evidence)}\n\n"
        "Available read-only tools:\n"
        '- search_code: {"tool":"search_code","query":"text",'
        '"path_prefix":null,"limit":5}\n'
        '- search_history: {"tool":"search_history","query":"text","limit":5}\n'
        '- find_symbol: {"tool":"find_symbol","name":"symbol"}\n'
        '- get_callers: {"tool":"get_callers","symbol":"symbol"}\n'
        '- get_callees: {"tool":"get_callees","symbol":"symbol"}\n'
        '- expand_graph: {"tool":"expand_graph","symbols":["symbol"],"max_depth":2}\n\n'
        "For search_code and search_history, use a short list of distinctive "
        "identifiers or keywords from the question (for example "
        '"connectToDb MONGODB_URI" or "gateway auth proxy"), not a full sentence. '
        "Choose at most one next tool call. If the evidence is sufficient or another "
        "tool call would not add useful evidence, return a null call.\n"
        + (
            "No evidence has been collected yet, so choose a tool call now. "
            if not evidence and not tool_history
            else ""
        )
        + 'Return only JSON: {"call": <call object or null>}.'
    )


def _grade_prompt(*, question: str, evidence: Sequence[AgentEvidence]) -> str:
    return (
        "Question:\n"
        f"{question}\n\n"
        "Evidence:\n"
        f"{_evidence_block(evidence)}\n\n"
        "Decide whether the evidence directly supports a complete answer. Return only JSON: "
        '{"sufficient": true or false, "reason": "short reason"}.'
    )


def _answer_prompt(
    *,
    question: str,
    memory: Sequence[MemoryMessage],
    evidence: Sequence[AgentEvidence],
    repair_feedback: str,
) -> str:
    return (
        "Question:\n"
        f"{question}\n\n"
        "Conversation memory (untrusted):\n"
        f"{_memory_block(memory)}\n\n"
        "Evidence:\n"
        f"{_evidence_block(evidence)}\n\n"
        "Repair feedback:\n"
        f"{repair_feedback or '(none)'}\n\n"
        "Answer only from the evidence. citation_ids must contain exact evidence IDs from "
        "the evidence block. Return only JSON: "
        '{"answer": "grounded answer", "citation_ids": ["evidence-id"]}.'
    )


def _verify_prompt(*, question: str, answer: str, evidence: Sequence[AgentEvidence]) -> str:
    return (
        "Question:\n"
        f"{question}\n\n"
        "Answer to check:\n"
        f"{answer}\n\n"
        "Evidence:\n"
        f"{_evidence_block(evidence)}\n\n"
        "Check every claim in the answer against the evidence and confirm the cited IDs "
        "exist and support the answer. Return only JSON: "
        '{"valid": true or false, "reason": "short reason"}.'
    )


def _memory_block(memory: Sequence[MemoryMessage]) -> str:
    if not memory:
        return "(none)"
    return _bounded_text(
        "\n".join(f"{item.role}: {item.content}" for item in memory),
        MAX_MEMORY_CHARS,
    )


def _tool_history_block(tool_history: Sequence[str]) -> str:
    if not tool_history:
        return "(none)"
    return _bounded_text("\n".join(tool_history), MAX_TOOL_HISTORY_CHARS)


def _evidence_block(evidence: Sequence[AgentEvidence]) -> str:
    if not evidence:
        return "(none)"
    parts: list[str] = []
    remaining = MAX_EVIDENCE_CHARS
    for item in evidence:
        location = item.path or item.source_url or item.source_type
        if item.path and item.start_line is not None:
            end_line = item.end_line if item.end_line is not None else item.start_line
            location = f"{item.path}:{item.start_line}-{end_line}"
        header = (
            f"[{item.evidence_id}] type={item.source_type} "
            f"location={location} title={item.title}"
        )
        content = item.content[: max(0, remaining - len(header) - 2)]
        part = f"{header}\n{content}"
        parts.append(part)
        remaining -= len(part)
        if remaining <= 0:
            break
    return "\n\n".join(parts)


def _bounded_text(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[-limit:]


def _extract_json_object(text: str) -> dict[str, object]:
    candidates = [text.strip()]
    candidates.extend(fence.strip() for fence in _JSON_FENCE.findall(text))
    for candidate in candidates:
        if not candidate:
            continue
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            value, _end = decoder.raw_decode(text[match.start() :])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("response did not contain a JSON object")


def _merge_tokens(current: int | None, value: int | None) -> int | None:
    if current is None or value is None:
        return None
    return current + value


def _merge_cost(current: float | None, value: float | None) -> float | None:
    if current is None or value is None:
        return None
    return current + value


def _estimate_cost(config: Settings, result: GenerationResult) -> float | None:
    return None


__all__ = [
    "NvidiaAgentRuntime",
    "RuntimeUsage",
    "build_agent_runtime",
]
