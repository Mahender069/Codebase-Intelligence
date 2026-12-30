from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field


class CodeSearchCall(BaseModel):
    tool: Literal["search_code"]
    query: str = Field(min_length=1, max_length=500)
    path_prefix: str | None = Field(default=None, max_length=256)
    limit: int = Field(default=5, ge=1, le=8)
    model_config = ConfigDict(extra="forbid")


class HistorySearchCall(BaseModel):
    tool: Literal["search_history"]
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=8)
    model_config = ConfigDict(extra="forbid")


class FindSymbolCall(BaseModel):
    tool: Literal["find_symbol"]
    name: str = Field(min_length=1, max_length=256)
    model_config = ConfigDict(extra="forbid")


class CallGraphCall(BaseModel):
    tool: Literal["get_callers", "get_callees"]
    symbol: str = Field(min_length=1, max_length=512)
    model_config = ConfigDict(extra="forbid")


class ExpandGraphCall(BaseModel):
    tool: Literal["expand_graph"]
    symbols: list[str] = Field(min_length=1, max_length=5)
    max_depth: int = Field(default=2, ge=1, le=3)
    model_config = ConfigDict(extra="forbid")


AgentToolCall = Annotated[
    CodeSearchCall | HistorySearchCall | FindSymbolCall | CallGraphCall | ExpandGraphCall,
    Field(discriminator="tool"),
]


class ToolPlan(BaseModel):
    call: AgentToolCall | None = None


class MemoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8_000)


class FileCitation(BaseModel):
    path: str = Field(max_length=512)
    status: str = Field(max_length=32)


class AgentEvidence(BaseModel):
    evidence_id: str = Field(min_length=1, max_length=64)
    source_type: str = Field(min_length=1, max_length=32)
    title: str = Field(max_length=1_000)
    content: str = Field(max_length=8_000)
    source_url: str | None = Field(default=None, max_length=2_048)
    path: str | None = Field(default=None, max_length=512)
    start_line: int | None = None
    end_line: int | None = None
    score: float = 0
    files: list[FileCitation] = Field(default_factory=list, max_length=100)


class EvidenceGrade(BaseModel):
    sufficient: bool
    reason: str = Field(default="", max_length=500)


class DraftAnswer(BaseModel):
    answer: str = Field(min_length=1, max_length=12_000)
    citation_ids: list[str] = Field(default_factory=list, max_length=20)


class AnswerVerification(BaseModel):
    valid: bool
    reason: str = Field(default="", max_length=500)


class AgentState(TypedDict, total=False):
    tenant_id: str
    repository_id: str
    question: str
    memory: list[MemoryMessage]
    evidence: list[AgentEvidence]
    tool_history: list[str]
    planned_call: AgentToolCall | None
    plan_finished: bool
    step_count: int
    repair_count: int
    repair_feedback: str
    evidence_grade: EvidenceGrade
    draft: DraftAnswer
    answer: str
    citation_ids: list[str]
    insufficient: bool
    verification: AnswerVerification


@dataclass(frozen=True)
class AgentStreamEvent:
    node: str
    step_count: int
    tool: str | None = None
    state: AgentState | None = None
