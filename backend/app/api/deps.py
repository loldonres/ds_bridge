from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid_api_key_error
from app.core.security import decode_access_token
from app.db.models import AdminUser
from app.db.session import get_db
from app.services.token_service import TokenContext, TokenService

bearer_scheme = HTTPBearer(auto_error=False)


async def get_token_ctx(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> TokenContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise invalid_api_key_error()
    return await TokenService().authenticate(db, credentials.credentials)


async def verify_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> AdminUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    subject = decode_access_token(credentials.credentials)
    if not subject:
        raise HTTPException(status_code=401, detail="Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    admin = await db.get(AdminUser, subject)
    if admin is None:
        raise HTTPException(status_code=401, detail="Admin not found", headers={"WWW-Authenticate": "Bearer"})
    return admin


def get_pool(request: Request):
    return request.app.state.pool


def get_selector_loader(request: Request):
    return request.app.state.selector_loader


def get_bridge_service(request: Request):
    return request.app.state.bridge_service
