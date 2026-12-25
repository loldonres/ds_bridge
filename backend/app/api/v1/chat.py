from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_bridge_service, get_token_ctx
from app.db.session import get_db
from app.schemas.openai import ChatCompletionRequest
from app.services.token_service import TokenContext

router = APIRouter(tags=["OpenAI-compatible"])


@router.post("/chat/completions")
async def chat_completions(
    request: ChatCompletionRequest,
    http_request: Request,
    token: TokenContext = Depends(get_token_ctx),
    db: AsyncSession = Depends(get_db),
    bridge_service=Depends(get_bridge_service),
    x_conversation_id: str | None = Header(default=None, alias="X-Conversation-Id"),
    x_new_chat: str | None = Header(default=None, alias="X-New-Chat"),
):
    new_chat = bool(x_new_chat and x_new_chat.strip().lower() in ("1", "true", "yes", "on"))
    forwarded = (http_request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    client_ip = forwarded or (http_request.client.host if http_request.client else "unknown")
    return await bridge_service.chat_completion(
        request=request,
        token=token,
        db=db,
        x_conversation_id=x_conversation_id,
        x_new_chat=new_chat,
        client_ip=client_ip,
    )
