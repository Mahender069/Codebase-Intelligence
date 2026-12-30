from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.api.dependencies import Principal, get_db, require_principal
from app.core.config import settings
from app.core.result_cache import RedisResultCache
from app.models import RepositoryRecord
from app.repositories.tenant import (
    delete_repository,
    get_conversation,
    get_conversation_messages,
    get_repository,
    get_repository_source,
    list_conversations,
    list_repositories,
    upsert_feedback,
)
from app.schemas.auth import (
    ConversationMessageResponse,
    ConversationResponse,
    ConversationSummaryResponse,
    FeedbackRequest,
    RepositoryCreateRequest,
    RepositoryCreateResponse,
    RepositoryResponse,
    RepositorySourceFragment,
    RepositorySourceResponse,
)
from app.services.ingestion import (
    IngestionQueueUnavailableError,
    enqueue_public_repository,
    enqueue_zip_archive,
    get_ingestion_status,
    reindex_repository,
)

router = APIRouter(tags=["workspace"])


def _repository_response(repository: RepositoryRecord) -> RepositoryResponse:
    return RepositoryResponse(
        id=repository.id,
        source_url=repository.source_url,
        source_type=repository.source_type,
        history_enabled=repository.history_enabled,
        last_indexed_at=repository.last_indexed_at,
    )


async def _upload_chunks(upload: UploadFile) -> AsyncIterator[bytes]:
    while chunk := await upload.read(1024 * 1024):
        yield chunk


@router.get("/repositories", response_model=list[RepositoryResponse])
async def repositories(
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> list[RepositoryResponse]:
    stored = await list_repositories(session, tenant_id=principal.tenant_id)
    return [_repository_response(item) for item in stored]


@router.post(
    "/repositories",
    response_model=RepositoryCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_repository(
    payload: RepositoryCreateRequest,
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> RepositoryCreateResponse:
    try:
        result = await enqueue_public_repository(
            payload.repo_url.strip(),
            include_history=payload.include_history,
            tenant_id=principal.tenant_id,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except IngestionQueueUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ingestion queue is unavailable",
        ) from error
    repository = await get_repository(
        session,
        tenant_id=principal.tenant_id,
        repository_id=str(result["repository_id"]),
    )
    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Ingestion did not persist the repository",
        )
    return RepositoryCreateResponse(
        id=repository.id,
        source_url=repository.source_url,
        source_type=repository.source_type,
        history_enabled=repository.history_enabled,
        job_id=str(result["job_id"]),
        status=str(result["status"]),
        queued=int(result["queued"]),
    )


@router.post(
    "/repositories/archive",
    response_model=RepositoryCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_archive_repository(
    request: Request,
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> RepositoryCreateResponse:
    form = await request.form(max_files=1, max_fields=0)
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        await form.close()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A ZIP archive file is required",
        )
    try:
        result = await enqueue_zip_archive(
            _upload_chunks(upload),
            tenant_id=principal.tenant_id,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    except IngestionQueueUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ingestion queue is unavailable",
        ) from error
    finally:
        await form.close()

    repository = await get_repository(
        session,
        tenant_id=principal.tenant_id,
        repository_id=str(result["repository_id"]),
    )
    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Ingestion did not persist the repository",
        )
    return RepositoryCreateResponse(
        id=repository.id,
        source_url=repository.source_url,
        source_type=repository.source_type,
        history_enabled=repository.history_enabled,
        job_id=str(result["job_id"]),
        status=str(result["status"]),
        queued=int(result["queued"]),
    )


@router.post(
    "/repositories/{repository_id}/reindex",
    response_model=RepositoryCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reindex(
    repository_id: str,
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> RepositoryCreateResponse:
    try:
        result = await reindex_repository(repository_id, tenant_id=principal.tenant_id)
    except IngestionQueueUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ingestion queue is unavailable",
        ) from error
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found",
        )
    repository = await get_repository(
        session,
        tenant_id=principal.tenant_id,
        repository_id=repository_id,
    )
    if repository is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    return RepositoryCreateResponse(
        id=repository_id,
        source_url=repository.source_url,
        source_type=repository.source_type,
        history_enabled=repository.history_enabled,
        job_id=str(result["job_id"]),
        status=str(result["status"]),
        queued=int(result["queued"]),
    )


@router.get("/repositories/{repository_id}/ingestion/{job_id}")
async def repository_ingestion_status(
    repository_id: str,
    job_id: str,
    principal: Principal = Depends(require_principal),
) -> dict[str, Any]:
    result = await get_ingestion_status(job_id, tenant_id=principal.tenant_id)
    if result is None or result.get("repository_id") not in {None, repository_id}:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ingestion job not found",
        )
    return result


@router.get(
    "/repositories/{repository_id}/source",
    response_model=RepositorySourceResponse,
)
async def repository_source(
    repository_id: str,
    path: str = Query(min_length=1, max_length=512),
    start_line: int = Query(default=1, ge=1, le=100_000),
    end_line: int = Query(default=40, ge=1, le=100_000),
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> RepositorySourceResponse:
    normalized_path = path.replace("\\", "/").strip()
    segments = normalized_path.split("/")
    if (
        not normalized_path
        or normalized_path.startswith("/")
        or any(segment in {"", ".", ".."} for segment in segments)
        or "\x00" in normalized_path
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="path must be a normalized repository-relative path",
        )
    if end_line < start_line or end_line - start_line > 400:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_line must be within 400 lines of start_line",
        )
    repository = await get_repository(
        session,
        tenant_id=principal.tenant_id,
        repository_id=repository_id,
    )
    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found",
        )
    fragments = await get_repository_source(
        session,
        tenant_id=principal.tenant_id,
        repository_id=repository_id,
        path=normalized_path,
        start_line=start_line,
        end_line=end_line,
    )
    if not fragments:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Source range not found",
        )
    return RepositorySourceResponse(
        repository_id=repository_id,
        path=normalized_path,
        start_line=start_line,
        end_line=end_line,
        fragments=[
            RepositorySourceFragment(
                path=fragment.file_path,
                start_line=fragment.start_line or 1,
                end_line=fragment.end_line or fragment.start_line or 1,
                content=fragment.content,
                symbol=fragment.symbol,
                language=fragment.language,
            )
            for fragment in fragments
        ],
    )


@router.delete(
    "/repositories/{repository_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_repository(
    repository_id: str,
    response: Response,
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> Response:
    if principal.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace owner privileges are required",
        )
    repository = await get_repository(
        session,
        tenant_id=principal.tenant_id,
        repository_id=repository_id,
    )
    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found",
        )
    cache = RedisResultCache.from_url(settings.redis_url)
    try:
        await cache.delete_repository(
            tenant_id=principal.tenant_id,
            repository_id=repository_id,
        )
    except RedisError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Repository cache could not be invalidated",
        ) from error
    finally:
        await cache.aclose()
    await delete_repository(
        session,
        tenant_id=principal.tenant_id,
        repository_id=repository_id,
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/conversations", response_model=list[ConversationSummaryResponse])
async def conversations(
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> list[ConversationSummaryResponse]:
    records = await list_conversations(session, tenant_id=principal.tenant_id, limit=100)
    return [
        ConversationSummaryResponse(
            id=item.id,
            repository_id=item.repository_id,
            updated_at=item.updated_at,
        )
        for item in records
    ]


@router.get("/conversations/{conversation_id}", response_model=ConversationResponse)
async def conversation_detail(
    conversation_id: str,
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> ConversationResponse:
    conversation = await get_conversation(
        session,
        tenant_id=principal.tenant_id,
        conversation_id=conversation_id,
    )
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    messages = await get_conversation_messages(session, conversation_id=conversation.id)
    return ConversationResponse(
        id=conversation.id,
        repository_id=conversation.repository_id,
        updated_at=conversation.updated_at,
        messages=[
            ConversationMessageResponse(
                id=message.id,
                role=message.role,
                content=message.content,
                created_at=message.created_at,
            )
            for message in messages
        ],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_conversation(
    conversation_id: str,
    response: Response,
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> Response:
    conversation = await get_conversation(
        session,
        tenant_id=principal.tenant_id,
        conversation_id=conversation_id,
    )
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    await session.delete(conversation)
    await session.commit()
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def submit_feedback(
    payload: FeedbackRequest,
    response: Response,
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> Response:
    feedback = await upsert_feedback(
        session,
        message_id=payload.message_id,
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        rating=payload.rating,
        comment=payload.comment,
    )
    if feedback is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assistant message not found",
        )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
