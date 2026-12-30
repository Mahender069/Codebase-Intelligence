from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    model_config = ConfigDict(extra="forbid")


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    model_config = ConfigDict(extra="forbid")


class AuthUser(BaseModel):
    id: str
    email: EmailStr
    tenant_id: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    csrf_token: str
    user: AuthUser


class CsrfResponse(BaseModel):
    csrf_token: str


class FeedbackRequest(BaseModel):
    message_id: str = Field(min_length=1, max_length=36)
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=2_000)
    model_config = ConfigDict(extra="forbid")


class RepositoryCreateRequest(BaseModel):
    repo_url: str = Field(min_length=1, max_length=1_024)
    include_history: bool = False
    model_config = ConfigDict(extra="forbid")


class RepositoryResponse(BaseModel):
    id: str
    source_url: str
    source_type: str
    history_enabled: bool
    last_indexed_at: datetime | None


class RepositoryCreateResponse(BaseModel):
    id: str
    source_url: str
    source_type: str
    history_enabled: bool
    job_id: str
    status: str
    queued: int


class RepositorySourceFragment(BaseModel):
    path: str
    start_line: int
    end_line: int
    content: str
    symbol: str | None
    language: str | None


class RepositorySourceResponse(BaseModel):
    repository_id: str
    path: str
    start_line: int
    end_line: int
    fragments: list[RepositorySourceFragment]


class ConversationSummaryResponse(BaseModel):
    id: str
    repository_id: str
    updated_at: datetime


class ConversationMessageResponse(BaseModel):
    id: str
    role: str
    content: str
    created_at: datetime


class ConversationResponse(BaseModel):
    id: str
    repository_id: str
    updated_at: datetime
    messages: list[ConversationMessageResponse]
