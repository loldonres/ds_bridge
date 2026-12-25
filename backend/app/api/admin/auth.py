from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import verify_admin
from app.core.security import create_access_token
from app.db.models import AdminUser
from app.db.session import get_db
from app.schemas.admin import AdminMe, LoginRequest, LoginResponse
from app.services.token_service import TokenService

router = APIRouter(tags=["admin"])


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> LoginResponse:
    admin = await TokenService().authenticate_admin(db, payload.email, payload.password)
    if admin is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return LoginResponse(access_token=create_access_token(admin.id))


@router.get("/me", response_model=AdminMe)
async def me(admin: AdminUser = Depends(verify_admin)) -> AdminMe:
    return AdminMe.model_validate(admin)
