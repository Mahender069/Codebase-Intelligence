from collections.abc import AsyncIterator
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import AsyncSessionLocal
from app.models import UserRecord
from app.repositories.auth import get_membership
from app.services.auth import decode_access_token

_bearer = HTTPBearer(auto_error=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        yield session


@dataclass(frozen=True)
class Principal:
    user_id: str
    email: str
    tenant_id: str
    auth_version: int
    role: str


async def require_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise unauthorized
    try:
        claims = decode_access_token(credentials.credentials)
    except jwt.InvalidTokenError as error:
        raise unauthorized from error
    except RuntimeError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured",
        ) from error

    user_id = claims["sub"]
    tenant_id = claims["tenant_id"]
    auth_version = claims["ver"]
    if (
        not isinstance(user_id, str)
        or not isinstance(tenant_id, str)
        or not isinstance(auth_version, int)
    ):
        raise unauthorized

    async with AsyncSessionLocal() as session:
        user = await session.get(UserRecord, user_id)
        if user is None or not user.is_active or user.auth_version != auth_version:
            raise unauthorized
        membership = await get_membership(session, user_id=user_id, tenant_id=tenant_id)
        if membership is None:
            raise unauthorized
        return Principal(
            user_id=user.id,
            email=user.email,
            tenant_id=tenant_id,
            auth_version=user.auth_version,
            role=membership.role,
        )
