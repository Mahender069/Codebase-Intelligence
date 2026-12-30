from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime import RuntimeUsage
from app.agent.types import AgentEvidence, AgentState, MemoryMessage
from app.models import (
    AgentEvidenceRecord,
    AgentTraceRecord,
    AgentUsageRecord,
    ConversationMessageRecord,
    ConversationRecord,
    RepositoryRecord,
)

CONVERSATION_RETENTION_DAYS = 30
MAX_MEMORY_MESSAGES = 10


async def start_chat_turn(
    session: AsyncSession,
    *,
    tenant_id: str,
    repository_id: str,
    question: str,
    conversation_id: str | None,
) -> tuple[str, str, list[MemoryMessage]]:
    repository = await session.scalar(
        select(RepositoryRecord).where(
            RepositoryRecord.id == repository_id,
            RepositoryRecord.tenant_id == tenant_id,
        )
    )
    if repository is None:
        raise ValueError("Repository was not found")

    now = datetime.now(timezone.utc)
    await expire_conversations(session, now=now)
    conversation: ConversationRecord | None = None
    if conversation_id is not None:
        conversation = await session.scalar(
            select(ConversationRecord).where(
                ConversationRecord.id == conversation_id,
                ConversationRecord.tenant_id == tenant_id,
                ConversationRecord.repository_id == repository_id,
                ConversationRecord.expires_at > now,
            )
        )
        if conversation is None:
            raise ValueError("Conversation was not found or has expired")
    else:
        conversation = ConversationRecord(
            id=str(uuid4()),
            tenant_id=tenant_id,
            repository_id=repository_id,
            expires_at=now + timedelta(days=CONVERSATION_RETENTION_DAYS),
        )
        session.add(conversation)
        await session.flush()

    previous_messages = (
        await session.scalars(
            select(ConversationMessageRecord)
            .where(ConversationMessageRecord.conversation_id == conversation.id)
            .order_by(
                ConversationMessageRecord.created_at.desc(),
                ConversationMessageRecord.id.desc(),
            )
            .limit(MAX_MEMORY_MESSAGES)
        )
    ).all()
    memory: list[MemoryMessage] = []
    for message in reversed(previous_messages):
        if message.role == "user":
            memory.append(MemoryMessage(role="user", content=message.content))
        elif message.role == "assistant":
            memory.append(MemoryMessage(role="assistant", content=message.content))
        else:
            raise ValueError("Conversation contains an unsupported message role")

    trace_id = str(uuid4())
    conversation.updated_at = now
    conversation.expires_at = now + timedelta(days=CONVERSATION_RETENTION_DAYS)
    session.add(
        ConversationMessageRecord(
            id=str(uuid4()),
            conversation_id=conversation.id,
            role="user",
            content=question,
            created_at=now,
        )
    )
    session.add(
        AgentTraceRecord(
            id=trace_id,
            conversation_id=conversation.id,
            tenant_id=tenant_id,
            status="running",
            tool_steps=0,
            trace_metadata={},
        )
    )
    await session.commit()
    return conversation.id, trace_id, memory


async def finish_chat_turn(
    session: AsyncSession,
    *,
    conversation_id: str,
    trace_id: str,
    tenant_id: str,
    state: AgentState | None,
    status: str,
    elapsed_ms: float,
    usage: RuntimeUsage | None = None,
) -> str | None:
    conversation = await session.scalar(
        select(ConversationRecord).where(
            ConversationRecord.id == conversation_id,
            ConversationRecord.tenant_id == tenant_id,
        )
    )
    trace = await session.scalar(
        select(AgentTraceRecord).where(
            AgentTraceRecord.id == trace_id,
            AgentTraceRecord.conversation_id == conversation_id,
            AgentTraceRecord.tenant_id == tenant_id,
        )
    )
    if conversation is None or trace is None:
        raise ValueError("Conversation trace was not found")

    now = datetime.now(timezone.utc)
    trace.status = status
    trace.completed_at = now
    trace.tool_steps = state.get("step_count", 0) if state else 0
    trace.trace_metadata = {
        "tools": state.get("tool_history", []) if state else [],
        "insufficient": state.get("insufficient", False) if state else False,
        "verification_valid": (
            state["verification"].valid if state is not None and "verification" in state else None
        ),
    }
    assistant_message_id: str | None = None
    if state is not None:
        for evidence in state.get("evidence", []):
            _add_evidence(session, trace_id, evidence)
        if status in {"completed", "insufficient"}:
            assistant_message_id = str(uuid4())
            session.add(
                ConversationMessageRecord(
                    id=assistant_message_id,
                    conversation_id=conversation_id,
                    role="assistant",
                    content=state.get("answer", ""),
                    created_at=now,
                )
            )
    conversation.updated_at = now
    conversation.expires_at = now + timedelta(days=CONVERSATION_RETENTION_DAYS)
    session.add(
        AgentUsageRecord(
            trace_id=trace_id,
            elapsed_ms=max(0.0, elapsed_ms),
            provider=usage.provider if usage else None,
            model=usage.model if usage else None,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
            cost_usd=usage.cost_usd if usage else None,
        )
    )
    await session.commit()
    return assistant_message_id


def _add_evidence(
    session: AsyncSession,
    trace_id: str,
    evidence: AgentEvidence,
) -> None:
    excerpt_hash = hashlib.sha256(evidence.content.encode()).hexdigest()
    session.add(
        AgentEvidenceRecord(
            id=str(uuid4()),
            trace_id=trace_id,
            evidence_id=evidence.evidence_id,
            source_type=evidence.source_type,
            source_url=evidence.source_url,
            file_path=evidence.path,
            start_line=evidence.start_line,
            end_line=evidence.end_line,
            score=evidence.score,
            excerpt_hash=excerpt_hash,
        )
    )


async def expire_conversations(session: AsyncSession, *, now: datetime | None = None) -> int:
    expiration_time = now or datetime.now(timezone.utc)
    conversation_ids = list(
        (
            await session.scalars(
                select(ConversationRecord.id).where(
                    ConversationRecord.expires_at <= expiration_time
                )
            )
        ).all()
    )
    if not conversation_ids:
        return 0
    trace_ids = list(
        (
            await session.scalars(
                select(AgentTraceRecord.id).where(
                    AgentTraceRecord.conversation_id.in_(conversation_ids)
                )
            )
        ).all()
    )
    if trace_ids:
        await session.execute(
            delete(AgentEvidenceRecord).where(AgentEvidenceRecord.trace_id.in_(trace_ids))
        )
        await session.execute(
            delete(AgentUsageRecord).where(AgentUsageRecord.trace_id.in_(trace_ids))
        )
        await session.execute(delete(AgentTraceRecord).where(AgentTraceRecord.id.in_(trace_ids)))
    await session.execute(
        delete(ConversationMessageRecord).where(
            ConversationMessageRecord.conversation_id.in_(conversation_ids)
        )
    )
    await session.execute(
        delete(ConversationRecord).where(ConversationRecord.id.in_(conversation_ids))
    )
    return len(conversation_ids)
