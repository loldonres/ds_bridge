from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import verify_admin
from app.db.models import ApiToken
from app.db.session import get_db
from app.schemas.admin import TokenCreate, TokenCreated, TokenOut, TokenUpdate
from app.services.token_service import TokenService

router = APIRouter(prefix="/tokens", tags=["admin-tokens"], dependencies=[Depends(verify_admin)])


def _to_out(record: ApiToken) -> TokenOut:
    return TokenOut(
        id=record.id,
        name=record.name,
        token_prefix=record.token_prefix,
        is_active=record.is_active,
        rpm_limit=record.rpm_limit,
        rpd_limit=record.rpd_limit,
        allowed_models=record.allowed_models,
        expires_at=record.expires_at,
        last_used_at=record.last_used_at,
        total_requests=record.total_requests,
        created_at=record.created_at,
    )


@router.get("", response_model=list[TokenOut])
async def list_tokens(db: AsyncSession = Depends(get_db)) -> list[TokenOut]:
    records = await TokenService().list_tokens(db)
    return [_to_out(record) for record in records]


@router.post("", response_model=TokenCreated, status_code=201)
async def create_token(payload: TokenCreate, db: AsyncSession = Depends(get_db)) -> TokenCreated:
    record, full_token = await TokenService().create_token(db, payload)
    return TokenCreated(**_to_out(record).model_dump(), token=full_token)


@router.patch("/{token_id}", response_model=TokenOut)
async def update_token(token_id: str, payload: TokenUpdate, db: AsyncSession = Depends(get_db)) -> TokenOut:
    record = await TokenService().update_token(db, token_id, payload)
    if record is None:
        raise HTTPException(status_code=404, detail="Token not found")
    return _to_out(record)


@router.delete("/{token_id}", status_code=204)
async def delete_token(token_id: str, db: AsyncSession = Depends(get_db)) -> Response:
    deleted = await TokenService().delete_token(db, token_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Token not found")
    return Response(status_code=204)
