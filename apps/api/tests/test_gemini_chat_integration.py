from __future__ import annotations

import json
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.gemini_runtime import GeminiAgentRuntime
from app.agent.prompts import ANSWER_RULE, GRADING_RULE, PLANNING_RULE, VERIFICATION_RULE
from app.agent.types import AgentEvidence, AgentToolCall
from app.core.config import settings
from app.db.base import Base
from app.models import AgentUsageRecord, ConversationMessageRecord, RepositoryRecord
from app.providers.gemini import GenerationResult
from app.services import chat as chat_service


class ScriptedGeminiProvider:
    generation_model = "gemini-integration-test"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        max_output_tokens: int,
    ) -> GenerationResult:
        del max_output_tokens
        self.calls.append((system_instruction, prompt))
        if (
            system_instruction == PLANNING_RULE
            and len([call for call in self.calls if call[0] == PLANNING_RULE]) == 1
        ):
            payload: object = {
                "call": {
                    "tool": "search_code",
                    "query": "mongoose.connect MONGODB_URI",
                    "limit": 5,
                }
            }
        elif system_instruction == GRADING_RULE:
            payload = {"sufficient": True, "reason": "The file directly answers the question"}
        elif system_instruction == ANSWER_RULE:
            payload = {
                "answer": (
                    "The auth service connects with Mongoose using the MONGODB_URI "
                    "environment variable."
                ),
                "citation_ids": ["file-1"],
            }
        elif system_instruction == VERIFICATION_RULE:
            payload = {"valid": True, "reason": "Grounded in file-1"}
        else:
            raise AssertionError(f"Unexpected system instruction: {system_instruction!r}")
        return GenerationResult(
            text=json.dumps(payload),
            first_token_ms=8.0,
            input_tokens=10,
            output_tokens=5,
        )


class StaticTools:
    def __init__(self) -> None:
        self.calls: list[AgentToolCall] = []

    async def execute(
        self,
        call: AgentToolCall,
        *,
        tenant_id: str,
        repository_id: str,
    ) -> list[AgentEvidence]:
        assert tenant_id == "tenant-integration"
        assert repository_id
        self.calls.append(call)
        return [
            AgentEvidence(
                evidence_id="file-1",
                source_type="file",
                title="connectToDb.js",
                content=(
                    "const mongoose = require('mongoose')\n"
                    "await mongoose.connect(process.env.MONGODB_URI);"
                ),
                path="server/auth-service/src/database/connectToDb.js",
                start_line=1,
                end_line=6,
            )
        ]


@pytest.mark.asyncio
async def test_gemini_runtime_drives_chat_and_persists_usage(monkeypatch) -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository_id = str(uuid4())
    tenant_id = "tenant-integration"
    provider = ScriptedGeminiProvider()
    config = settings.model_copy(
        update={
            "gemini_api_key": "test-key",
            "gemini_input_cost_per_million_usd": 1.0,
            "gemini_output_cost_per_million_usd": 2.0,
        }
    )
    runtime = GeminiAgentRuntime(provider, config=config)
    tools = StaticTools()
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add(
                RepositoryRecord(
                    id=repository_id,
                    tenant_id=tenant_id,
                    source_url="https://github.com/Mahender069/BlogApplication",
                    source_type="github_public",
                )
            )
            await session.commit()

        monkeypatch.setattr(chat_service, "AsyncSessionLocal", session_factory)
        turn = await chat_service.begin_chat_turn(
            tenant_id=tenant_id,
            repository_id=repository_id,
            question="How does the auth service connect to MongoDB?",
            conversation_id=None,
        )
        events = [
            event
            async for event in chat_service.stream_chat_events(
                turn,
                runtime=runtime,
                tools=tools,
                tenant_id=tenant_id,
                repository_id=repository_id,
                question="How does the auth service connect to MongoDB?",
            )
        ]

        assert [event["event"] for event in events][-2:] == ["answer", "complete"]
        answer_event = events[-2]["data"]
        assert "Mongoose" in answer_event["answer"]
        assert answer_event["citations"][0]["path"].startswith("server/auth-service/")
        labels = {
            PLANNING_RULE: "plan",
            GRADING_RULE: "grade",
            ANSWER_RULE: "answer",
            VERIFICATION_RULE: "verify",
        }
        assert [labels.get(call[0], "?") for call in provider.calls] == [
            "plan",
            "grade",
            "answer",
            "verify",
        ]
        usage_payload = answer_event["usage"]
        assert usage_payload["provider"] == "gemini"
        assert usage_payload["model"] == "gemini-integration-test"
        assert usage_payload["input_tokens"] == 40
        assert usage_payload["output_tokens"] == 20
        assert usage_payload["cost_usd"] == pytest.approx(0.00008)
        assert events[-1]["data"]["status"] == "completed"
        assert len(tools.calls) == 1
        assert tools.calls[0].tool == "search_code"

        async with session_factory() as session:
            usage = await session.get(AgentUsageRecord, turn.trace_id)
            messages = (
                await session.scalars(
                    select(ConversationMessageRecord)
                    .where(ConversationMessageRecord.conversation_id == turn.conversation_id)
                    .order_by(ConversationMessageRecord.created_at)
                )
            ).all()
            assert usage is not None
            assert usage.provider == "gemini"
            assert usage.model == "gemini-integration-test"
            assert usage.input_tokens == 40
            assert usage.output_tokens == 20
            assert usage.cost_usd == pytest.approx(0.00008)
            assert usage.elapsed_ms >= 0
            assert [message.role for message in messages] == ["user", "assistant"]
            assert "Mongoose" in messages[-1].content
    finally:
        await engine.dispose()
