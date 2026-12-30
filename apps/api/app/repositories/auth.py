from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    RefreshTokenRecord,
    TenantMembershipRecord,
    TenantRecord,
    UserRecord,
)


async def get_user_by_email(session: AsyncSession, email: str) -> UserRecord | None:
    return await session.scalar(select(UserRecord).where(UserRecord.email == email))


async def get_membership(
    session: AsyncSession,
    *,
    user_id: str,
    tenant_id: str | None = None,
) -> TenantMembershipRecord | None:
    statement = select(TenantMembershipRecord).where(TenantMembershipRecord.user_id == user_id)
    if tenant_id is not None:
        statement = statement.where(TenantMembershipRecord.tenant_id == tenant_id)
    return await session.scalar(statement.order_by(TenantMembershipRecord.created_at).limit(1))


async def create_account(
    session: AsyncSession,
    *,
    user_id: str,
    email: str,
    password_hash: str,
    tenant_id: str,
    tenant_name: str,
) -> UserRecord:
    tenant = TenantRecord(id=tenant_id, name=tenant_name)
    user = UserRecord(
        id=user_id,
        email=email,
        password_hash=password_hash,
        is_active=True,
        auth_version=0,
    )
    session.add(tenant)
    await session.flush()
    session.add(user)
    await session.flush()
    session.add(TenantMembershipRecord(tenant_id=tenant_id, user_id=user_id, role="owner"))
    await session.flush()
    return user


async def add_refresh_token(
    session: AsyncSession,
    *,
    token_id: str,
    user_id: str,
    family_id: str,
    token_hash: str,
    expires_at: datetime,
) -> RefreshTokenRecord:
    record = RefreshTokenRecord(
        id=token_id,
        user_id=user_id,
        family_id=family_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    session.add(record)
    await session.flush()
    return record


async def lock_refresh_token(session: AsyncSession, token_hash: str) -> RefreshTokenRecord | None:
    return await session.scalar(
        select(RefreshTokenRecord)
        .where(RefreshTokenRecord.token_hash == token_hash)
        .with_for_update()
    )


async def revoke_refresh_family(
    session: AsyncSession, *, family_id: str, revoked_at: datetime
) -> None:
    await session.execute(
        update(RefreshTokenRecord)
        .where(
            RefreshTokenRecord.family_id == family_id,
            RefreshTokenRecord.revoked_at.is_(None),
        )
        .values(revoked_at=revoked_at)
    )


async def revoke_user_refresh_tokens(
    session: AsyncSession, *, user_id: str, revoked_at: datetime
) -> None:
    await session.execute(
        update(RefreshTokenRecord)
        .where(
            RefreshTokenRecord.user_id == user_id,
            RefreshTokenRecord.revoked_at.is_(None),
        )
        .values(revoked_at=revoked_at)
    )
