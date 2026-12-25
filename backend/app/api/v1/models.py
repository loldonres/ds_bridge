from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_token_ctx
from app.schemas.openai import ModelList, list_model_objects
from app.services.token_service import TokenContext

router = APIRouter(tags=["OpenAI-compatible"])


@router.get("/models", response_model=ModelList)
async def list_models(token: TokenContext = Depends(get_token_ctx)) -> ModelList:
    models = list_model_objects()
    if token.allowed_models is not None:
        allowed = set(token.allowed_models)
        models = [model for model in models if model.id in allowed]
    return ModelList(data=models)
