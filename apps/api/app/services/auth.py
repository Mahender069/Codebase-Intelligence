from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import RefreshTokenRecord, UserRecord
from app.repositories.auth import (
    add_refresh_token,
    create_account,
    get_membership,
    get_user_by_email,
    lock_refresh_token,
    revoke_refresh_family,
    revoke_user_refresh_tokens,
)

_PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19_456,
    parallelism=1,
    hash_len=32,
    salt_len=16,
)
_DUMMY_PASSWORD_HASH = _PASSWORD_HASHER.hash("invalid-login-timing-protection")


class AuthenticationError(Exception):
    pass


class DuplicateEmailError(Exception):
    pass


@dataclass(frozen=True)
class AuthSession:
    user: UserRecord
    tenant_id: str
    access_token: str
    refresh_token: str
    csrf_token: str


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_refresh_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(48)
    return token, _token_hash(token)


def _new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def _access_token(user: UserRecord, tenant_id: str) -> str:
    if not settings.jwt_secret_key:
        raise RuntimeError("JWT_SECRET_KEY must be configured before authentication is used")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.id,
        "tenant_id": tenant_id,
        "ver": user.auth_version,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
        "jti": str(uuid4()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, object]:
    if not settings.jwt_secret_key:
        raise RuntimeError("JWT_SECRET_KEY must be configured before authentication is used")
    payload: dict[str, object] = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=["HS256"],
        audience=settings.jwt_audience,
        issuer=settings.jwt_issuer,
        options={"require": ["sub", "tenant_id", "ver", "exp", "iat", "jti"]},
    )
    if (
        not isinstance(payload.get("sub"), str)
        or not isinstance(payload.get("tenant_id"), str)
        or not isinstance(payload.get("ver"), int)
    ):
        raise jwt.InvalidTokenError("Malformed access token")
    return payload


async def _new_auth_session(
    session: AsyncSession,
    *,
    user: UserRecord,
    tenant_id: str,
    family_id: str | None = None,
) -> AuthSession:
    now = datetime.now(timezone.utc)
    access_token = _access_token(user, tenant_id)
    refresh_token, refresh_hash = _new_refresh_token()
    await add_refresh_token(
        session,
        token_id=str(uuid4()),
        user_id=user.id,
        family_id=family_id or str(uuid4()),
        token_hash=refresh_hash,
        expires_at=now + timedelta(days=settings.refresh_token_days),
    )
    await session.commit()
    return AuthSession(
        user=user,
        tenant_id=tenant_id,
        access_token=access_token,
        refresh_token=refresh_token,
        csrf_token=_new_csrf_token(),
    )


async def register(
    session: AsyncSession,
    *,
    email: str,
    password: str,
) -> AuthSession:
    normalized_email = email.strip().casefold()
    if await get_user_by_email(session, normalized_email) is not None:
        raise DuplicateEmailError("An account with this email already exists")

    user_id = str(uuid4())
    tenant_id = str(uuid4())
    try:
        user = await create_account(
            session,
            user_id=user_id,
            email=normalized_email,
            password_hash=_PASSWORD_HASHER.hash(password),
            tenant_id=tenant_id,
            tenant_name=f"{normalized_email}'s workspace",
        )
        return await _new_auth_session(session, user=user, tenant_id=tenant_id)
    except IntegrityError as error:
        await session.rollback()
        if await get_user_by_email(session, normalized_email) is not None:
            raise DuplicateEmailError("An account with this email already exists") from error
        raise


async def login(
    session: AsyncSession,
    *,
    email: str,
    password: str,
) -> AuthSession:
    normalized_email = email.strip().casefold()
    user = await get_user_by_email(session, normalized_email)
    encoded_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    valid_password: bool
    try:
        valid_password = _PASSWORD_HASHER.verify(encoded_hash, password)
    except (VerificationError, InvalidHashError):
        valid_password = False
    if user is None or not valid_password or not user.is_active:
        raise AuthenticationError("Invalid email or password")
    if _PASSWORD_HASHER.check_needs_rehash(user.password_hash):
        user.password_hash = _PASSWORD_HASHER.hash(password)
    membership = await get_membership(session, user_id=user.id)
    if membership is None:
        raise AuthenticationError("Account has no active workspace")
    return await _new_auth_session(
        session,
        user=user,
        tenant_id=membership.tenant_id,
    )


async def rotate_refresh_token(session: AsyncSession, refresh_token: str) -> AuthSession:
    token_record = await lock_refresh_token(session, _token_hash(refresh_token))
    if token_record is None:
        raise AuthenticationError("Invalid refresh token")

    now = datetime.now(timezone.utc)
    if token_record.revoked_at is not None:
        await revoke_refresh_family(session, family_id=token_record.family_id, revoked_at=now)
        await session.commit()
        raise AuthenticationError("Refresh token reuse detected")
    expires_at = token_record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        token_record.revoked_at = now
        await session.commit()
        raise AuthenticationError("Refresh token has expired")

    user = await session.get(UserRecord, token_record.user_id)
    membership = (
        await get_membership(session, user_id=user.id)
        if user is not None and user.is_active
        else None
    )
    if user is None or membership is None:
        await revoke_refresh_family(session, family_id=token_record.family_id, revoked_at=now)
        await session.commit()
        raise AuthenticationError("Account is not active")

    access_token = _access_token(user, membership.tenant_id)
    new_token, new_hash = _new_refresh_token()
    token_record.revoked_at = now
    token_record.replaced_by_hash = new_hash
    await add_refresh_token(
        session,
        token_id=str(uuid4()),
        user_id=user.id,
        family_id=token_record.family_id,
        token_hash=new_hash,
        expires_at=now + timedelta(days=settings.refresh_token_days),
    )
    await session.commit()
    return AuthSession(
        user=user,
        tenant_id=membership.tenant_id,
        access_token=access_token,
        refresh_token=new_token,
        csrf_token=_new_csrf_token(),
    )


async def logout(session: AsyncSession, refresh_token: str | None) -> None:
    if not refresh_token:
        return
    record: RefreshTokenRecord | None = await lock_refresh_token(
        session, _token_hash(refresh_token)
    )
    if record is None:
        return
    await revoke_refresh_family(
        session,
        family_id=record.family_id,
        revoked_at=datetime.now(timezone.utc),
    )
    await session.commit()


async def logout_all(session: AsyncSession, user: UserRecord) -> None:
    await revoke_user_refresh_tokens(
        session,
        user_id=user.id,
        revoked_at=datetime.now(timezone.utc),
    )
    user.auth_version += 1
    await session.commit()
