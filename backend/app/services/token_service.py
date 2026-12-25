from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid_api_key_error
from app.core.security import generate_api_token, hash_password, verify_password, verify_token_hash
from app.db.models import AdminUser, ApiToken, utcnow
from app.schemas.admin import TokenCreate, TokenUpdate


@dataclass
class TokenContext:
    id: str
    name: str
    token_prefix: str
    rpm_limit: int
    rpd_limit: int
    allowed_models: list[str] | None


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class TokenService:
    async def create_token(self, db: AsyncSession, payload: TokenCreate) -> tuple[ApiToken, str]:
        full_token, prefix, token_hash = generate_api_token()
        record = ApiToken(
            name=payload.name,
            token_prefix=prefix,
            token_hash=token_hash,
            is_active=True,
            rpm_limit=payload.rpm_limit,
            rpd_limit=payload.rpd_limit,
            allowed_models=payload.allowed_models,
            expires_at=payload.expires_at,
        )
        db.add(record)
        await db.commit()
        await db.refresh(record)
        return record, full_token

    async def list_tokens(self, db: AsyncSession) -> list[ApiToken]:
        result = await db.execute(select(ApiToken).order_by(ApiToken.created_at.desc()))
        return list(result.scalars().all())

    async def get_token(self, db: AsyncSession, token_id: str) -> ApiToken | None:
        return await db.get(ApiToken, token_id)

    async def update_token(self, db: AsyncSession, token_id: str, payload: TokenUpdate) -> ApiToken | None:
        record = await db.get(ApiToken, token_id)
        if record is None:
            return None
        data = payload.model_dump(exclude_unset=True)
        for key, value in data.items():
            setattr(record, key, value)
        await db.commit()
        await db.refresh(record)
        return record

    async def delete_token(self, db: AsyncSession, token_id: str) -> bool:
        record = await db.get(ApiToken, token_id)
        if record is None:
            return False
        await db.delete(record)
        await db.commit()
        return True

    async def authenticate(self, db: AsyncSession, raw_token: str) -> TokenContext:
        if not raw_token or not raw_token.startswith("ds_live_"):
            raise invalid_api_key_error()
        result = await db.execute(select(ApiToken).where(ApiToken.token_prefix == raw_token[:14]))
        candidates = list(result.scalars().all())
        record = next((c for c in candidates if verify_token_hash(raw_token, c.token_hash)), None)
        if record is None or not record.is_active:
            raise invalid_api_key_error()
        expires_at = _as_utc(record.expires_at)
        if expires_at is not None and expires_at <= datetime.now(UTC):
            raise invalid_api_key_error()
        return TokenContext(
            id=record.id,
            name=record.name,
            token_prefix=record.token_prefix,
            rpm_limit=record.rpm_limit,
            rpd_limit=record.rpd_limit,
            allowed_models=record.allowed_models,
        )

    # ------------------------------------------------------------------ admins
    async def authenticate_admin(self, db: AsyncSession, email: str, password: str) -> AdminUser | None:
        result = await db.execute(select(AdminUser).where(AdminUser.email == email))
        admin = result.scalar_one_or_none()
        if admin is None:
            return None
        if not verify_password(password, admin.password_hash):
            return None
        return admin

    async def ensure_admin(self, db: AsyncSession, email: str, password: str) -> AdminUser:
        result = await db.execute(select(AdminUser).where(AdminUser.email == email))
        admin = result.scalar_one_or_none()
        if admin is not None:
            return admin
        admin = AdminUser(email=email, password_hash=hash_password(password), created_at=utcnow())
        db.add(admin)
        await db.commit()
        await db.refresh(admin)
        return admin
