from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ChunkRecord,
    ConversationFeedbackRecord,
    ConversationMessageRecord,
    ConversationRecord,
    RepositoryRecord,
)


async def list_repositories(session: AsyncSession, *, tenant_id: str) -> list[RepositoryRecord]:
    result = await session.scalars(
        select(RepositoryRecord)
        .where(RepositoryRecord.tenant_id == tenant_id)
        .order_by(RepositoryRecord.created_at.desc(), RepositoryRecord.id)
    )
    return list(result.all())


async def get_repository(
    session: AsyncSession, *, tenant_id: str, repository_id: str
) -> RepositoryRecord | None:
    return await session.scalar(
        select(RepositoryRecord).where(
            RepositoryRecord.tenant_id == tenant_id,
            RepositoryRecord.id == repository_id,
        )
    )


async def delete_repository(session: AsyncSession, *, tenant_id: str, repository_id: str) -> bool:
    repository = await get_repository(session, tenant_id=tenant_id, repository_id=repository_id)
    if repository is None:
        return False
    await session.delete(repository)
    await session.commit()
    return True


async def get_repository_source(
    session: AsyncSession,
    *,
    tenant_id: str,
    repository_id: str,
    path: str,
    start_line: int,
    end_line: int,
) -> list[ChunkRecord]:
    result = await session.scalars(
        select(ChunkRecord)
        .where(
            ChunkRecord.tenant_id == tenant_id,
            ChunkRecord.repository_id == repository_id,
            ChunkRecord.file_path == path,
            ChunkRecord.start_line.is_not(None),
            ChunkRecord.end_line.is_not(None),
            ChunkRecord.end_line >= start_line,
            ChunkRecord.start_line <= end_line,
        )
        .order_by(ChunkRecord.start_line, ChunkRecord.end_line, ChunkRecord.id)
        .limit(50)
    )
    return list(result.all())


async def list_conversations(
    session: AsyncSession, *, tenant_id: str, limit: int
) -> list[ConversationRecord]:
    result = await session.scalars(
        select(ConversationRecord)
        .where(
            ConversationRecord.tenant_id == tenant_id,
            ConversationRecord.expires_at > func.now(),
        )
        .order_by(ConversationRecord.updated_at.desc(), ConversationRecord.id)
        .limit(limit)
    )
    return list(result.all())


async def get_conversation(
    session: AsyncSession, *, tenant_id: str, conversation_id: str
) -> ConversationRecord | None:
    return await session.scalar(
        select(ConversationRecord).where(
            ConversationRecord.tenant_id == tenant_id,
            ConversationRecord.id == conversation_id,
            ConversationRecord.expires_at > func.now(),
        )
    )


async def get_conversation_messages(
    session: AsyncSession, *, conversation_id: str
) -> list[ConversationMessageRecord]:
    result = await session.scalars(
        select(ConversationMessageRecord)
        .where(ConversationMessageRecord.conversation_id == conversation_id)
        .order_by(ConversationMessageRecord.created_at, ConversationMessageRecord.id)
    )
    return list(result.all())


async def upsert_feedback(
    session: AsyncSession,
    *,
    message_id: str,
    user_id: str,
    tenant_id: str,
    rating: int,
    comment: str | None,
) -> ConversationFeedbackRecord | None:
    message = await session.scalar(
        select(ConversationMessageRecord)
        .join(
            ConversationRecord,
            ConversationRecord.id == ConversationMessageRecord.conversation_id,
        )
        .where(
            ConversationMessageRecord.id == message_id,
            ConversationMessageRecord.role == "assistant",
            ConversationRecord.tenant_id == tenant_id,
        )
    )
    if message is None:
        return None
    feedback = await session.scalar(
        select(ConversationFeedbackRecord).where(
            ConversationFeedbackRecord.message_id == message_id,
            ConversationFeedbackRecord.user_id == user_id,
        )
    )
    if feedback is None:
        feedback = ConversationFeedbackRecord(
            id=str(uuid4()),
            message_id=message_id,
            user_id=user_id,
            tenant_id=tenant_id,
            rating=rating,
            comment=comment,
        )
        session.add(feedback)
    else:
        feedback.rating = rating
        feedback.comment = comment
    await session.commit()
    return feedback
