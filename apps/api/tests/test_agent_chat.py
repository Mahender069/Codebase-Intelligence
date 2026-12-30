from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.types import (
    AgentEvidence,
    AgentToolCall,
    AnswerVerification,
    DraftAnswer,
    EvidenceGrade,
    MemoryMessage,
    ToolPlan,
)
from app.api.dependencies import Principal, require_principal
from app.api.v1 import chat as chat_module
from app.db.base import Base
from app.main import app
from app.models import (
    AgentEvidenceRecord,
    AgentTraceRecord,
    AgentUsageRecord,
    ConversationMessageRecord,
    ConversationRecord,
    RepositoryRecord,
)
from app.repositories.conversation import (
    expire_conversations,
    finish_chat_turn,
    start_chat_turn,
)
from app.services import chat as chat_service

client = TestClient(app)


class FakeRuntime:
    async def plan(
        self,
        *,
        system_instruction: str,
        question: str,
        memory: Sequence[MemoryMessage],
        evidence: Sequence[AgentEvidence],
        tool_history: Sequence[str],
    ) -> ToolPlan:
        return ToolPlan.model_validate(
            {"call": {"tool": "search_history", "query": "change rationale"}}
        )

    async def grade(
        self,
        *,
        system_instruction: str,
        question: str,
        evidence: Sequence[AgentEvidence],
    ) -> EvidenceGrade:
        return EvidenceGrade(sufficient=bool(evidence))

    async def answer(
        self,
        *,
        system_instruction: str,
        question: str,
        memory: Sequence[MemoryMessage],
        evidence: Sequence[AgentEvidence],
        repair_feedback: str,
    ) -> DraftAnswer:
        return DraftAnswer(
            answer="The change fixed pagination.",
            citation_ids=[evidence[0].evidence_id],
        )

    async def verify(
        self,
        *,
        system_instruction: str,
        question: str,
        answer: str,
        evidence: Sequence[AgentEvidence],
    ) -> AnswerVerification:
        return AnswerVerification(valid=True)


class FakeTools:
    async def execute(
        self,
        call: AgentToolCall,
        *,
        tenant_id: str,
        repository_id: str,
    ) -> list[AgentEvidence]:
        return [
            AgentEvidence(
                evidence_id="history-1",
                source_type="pull_request",
                title="Pagination fix",
                content="Updated boundary handling.",
                source_url="https://github.com/example/project/pull/42",
            )
        ]


class BlockingRuntime(FakeRuntime):
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def plan(
        self,
        *,
        system_instruction: str,
        question: str,
        memory: Sequence[MemoryMessage],
        evidence: Sequence[AgentEvidence],
        tool_history: Sequence[str],
    ) -> ToolPlan:
        self.started.set()
        await self.release.wait()
        return await super().plan(
            system_instruction=system_instruction,
            question=question,
            memory=memory,
            evidence=evidence,
            tool_history=tool_history,
        )


@pytest.mark.asyncio
async def test_conversation_messages_trace_evidence_usage_and_retention() -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    tenant_id = "tenant-test"
    repository_id = str(uuid4())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add(
                RepositoryRecord(
                    id=repository_id,
                    tenant_id=tenant_id,
                    source_url="https://github.com/example/project",
                    source_type="github_public",
                )
            )
            await session.commit()

            conversation_id, trace_id, memory = await start_chat_turn(
                session,
                tenant_id=tenant_id,
                repository_id=repository_id,
                question="Why was pagination changed?",
                conversation_id=None,
            )
            assert memory == []
            evidence = AgentEvidence(
                evidence_id="evidence-1",
                source_type="pull_request",
                title="Pagination boundary fix",
                content="The previous boundary excluded the last item.",
                source_url="https://github.com/example/project/pull/42",
                path="src/pagination.py",
                start_line=10,
                end_line=12,
            )
            state = {
                "step_count": 1,
                "tool_history": ['{"tool":"search_history"}'],
                "evidence": [evidence],
                "answer": "The last item was previously excluded.",
                "citation_ids": ["evidence-1"],
                "insufficient": False,
                "verification": AnswerVerification(valid=True),
            }
            await finish_chat_turn(
                session,
                conversation_id=conversation_id,
                trace_id=trace_id,
                tenant_id=tenant_id,
                state=state,
                status="completed",
                elapsed_ms=120,
            )

            messages = (
                await session.scalars(
                    select(ConversationMessageRecord)
                    .where(ConversationMessageRecord.conversation_id == conversation_id)
                    .order_by(ConversationMessageRecord.created_at)
                )
            ).all()
            trace = await session.get(AgentTraceRecord, trace_id)
            stored_evidence = (
                await session.scalars(
                    select(AgentEvidenceRecord).where(AgentEvidenceRecord.trace_id == trace_id)
                )
            ).all()
            usage = await session.get(AgentUsageRecord, trace_id)
            assert [message.role for message in messages] == ["user", "assistant"]
            assert trace is not None and trace.status == "completed"
            assert trace.trace_metadata["verification_valid"] is True
            assert len(stored_evidence) == 1
            assert stored_evidence[0].excerpt_hash
            assert usage is not None and usage.elapsed_ms == 120

            next_conversation, _next_trace, prior_memory = await start_chat_turn(
                session,
                tenant_id=tenant_id,
                repository_id=repository_id,
                question="What file?",
                conversation_id=conversation_id,
            )
            assert next_conversation == conversation_id
            assert [(item.role, item.content) for item in prior_memory] == [
                ("user", "Why was pagination changed?"),
                ("assistant", "The last item was previously excluded."),
            ]

            conversation = await session.get(ConversationRecord, conversation_id)
            assert conversation is not None
            conversation.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            await session.commit()
            assert await expire_conversations(session) == 1
            await session.commit()
            assert await session.get(ConversationRecord, conversation_id) is None
            assert not (
                await session.scalars(
                    select(AgentTraceRecord).where(
                        AgentTraceRecord.conversation_id == conversation_id
                    )
                )
            ).all()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_chat_service_streams_and_persists_verified_answer(monkeypatch) -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_id = str(uuid4())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add(
                RepositoryRecord(
                    id=repository_id,
                    tenant_id="default",
                    source_url="https://github.com/example/project",
                    source_type="github_public",
                )
            )
            await session.commit()

        monkeypatch.setattr(chat_service, "AsyncSessionLocal", session_factory)
        turn = await chat_service.begin_chat_turn(
            tenant_id="default",
            repository_id=repository_id,
            question="Why was pagination changed?",
            conversation_id=None,
        )
        events = [
            event
            async for event in chat_service.stream_chat_events(
                turn,
                runtime=FakeRuntime(),
                tools=FakeTools(),
                tenant_id="default",
                repository_id=repository_id,
                question="Why was pagination changed?",
            )
        ]

        assert [event["event"] for event in events][-2:] == ["answer", "complete"]
        assert events[-2]["data"]["citations"][0]["evidence_id"] == "history-1"
        assert events[-2]["data"]["message_id"]
        assert events[-1]["data"]["trace_id"] == turn.trace_id
        async with session_factory() as session:
            trace = await session.get(AgentTraceRecord, turn.trace_id)
            messages = (
                await session.scalars(
                    select(ConversationMessageRecord).where(
                        ConversationMessageRecord.conversation_id == turn.conversation_id
                    )
                )
            ).all()
            assert trace is not None and trace.status == "completed"
            assert sorted(message.role for message in messages) == ["assistant", "user"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_chat_cancellation_stops_graph_and_persists_cancelled_trace(monkeypatch) -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_id = str(uuid4())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add(
                RepositoryRecord(
                    id=repository_id,
                    tenant_id="default",
                    source_url="https://github.com/example/project",
                    source_type="github_public",
                )
            )
            await session.commit()

        monkeypatch.setattr(chat_service, "AsyncSessionLocal", session_factory)
        turn = await chat_service.begin_chat_turn(
            tenant_id="default",
            repository_id=repository_id,
            question="Why was pagination changed?",
            conversation_id=None,
        )
        runtime = BlockingRuntime()
        events = chat_service.stream_chat_events(
            turn,
            runtime=runtime,
            tools=FakeTools(),
            tenant_id="default",
            repository_id=repository_id,
            question="Why was pagination changed?",
        )
        assert (await anext(events))["event"] == "progress"
        pending = asyncio.create_task(anext(events))
        await runtime.started.wait()
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending

        async with session_factory() as session:
            trace = await session.get(AgentTraceRecord, turn.trace_id)
            assert trace is not None and trace.status == "cancelled"
            assert await session.get(AgentUsageRecord, turn.trace_id) is not None
    finally:
        await engine.dispose()


def test_chat_stream_requires_auth_and_selected_provider(monkeypatch) -> None:
    monkeypatch.setattr(app.state, "agent_runtime", None)
    response = client.post(
        "/api/v1/chat/stream",
        json={"repository_id": "repo-1", "query": "Where is auth handled?"},
    )
    assert response.status_code == 401

    async def authenticated_principal() -> Principal:
        return Principal(
            user_id="test-user",
            email="test@example.com",
            tenant_id="test-tenant",
            auth_version=0,
            role="owner",
        )

    app.dependency_overrides[require_principal] = authenticated_principal
    try:
        response = client.post(
            "/api/v1/chat/stream",
            json={"repository_id": "repo-1", "query": "Where is auth handled?"},
        )
        assert response.status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_sse_events_include_ordered_ids_and_json_payload() -> None:
    first = chat_module._sse(1, "meta", {"trace_id": "trace-1"})
    second = chat_module._sse(2, "complete", {"status": "completed"})
    assert first.startswith("id: 1\nevent: meta\n")
    assert '"trace_id":"trace-1"' in first
    assert second.startswith("id: 2\nevent: complete\n")
