from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from app.agent.types import (
    AgentEvidence,
    AnswerVerification,
    DraftAnswer,
    EvidenceGrade,
    MemoryMessage,
    ToolPlan,
)


@dataclass(frozen=True)
class RuntimeUsage:
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None


class AgentRuntime(Protocol):
    async def plan(
        self,
        *,
        system_instruction: str,
        question: str,
        memory: Sequence[MemoryMessage],
        evidence: Sequence[AgentEvidence],
        tool_history: Sequence[str],
    ) -> ToolPlan: ...

    async def grade(
        self,
        *,
        system_instruction: str,
        question: str,
        evidence: Sequence[AgentEvidence],
    ) -> EvidenceGrade: ...

    async def answer(
        self,
        *,
        system_instruction: str,
        question: str,
        memory: Sequence[MemoryMessage],
        evidence: Sequence[AgentEvidence],
        repair_feedback: str,
    ) -> DraftAnswer: ...

    async def verify(
        self,
        *,
        system_instruction: str,
        question: str,
        answer: str,
        evidence: Sequence[AgentEvidence],
    ) -> AnswerVerification: ...
