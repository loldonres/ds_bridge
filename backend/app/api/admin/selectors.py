from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_selector_loader, verify_admin
from app.bridge.selector_loader import SelectorValidationError
from app.schemas.admin import SelectorsResponse, SelectorsUpdateRequest
from app.services.session_service import register_bridge_event

router = APIRouter(prefix="/selectors", tags=["admin-selectors"], dependencies=[Depends(verify_admin)])


@router.get("", response_model=SelectorsResponse)
async def get_selectors(loader=Depends(get_selector_loader)) -> SelectorsResponse:
    return SelectorsResponse(
        yaml=loader.get_text(),
        version=loader.version,
        path=str(loader.path),
        updated_at=loader.updated_at,
    )


@router.put("", response_model=SelectorsResponse)
async def update_selectors(
    payload: SelectorsUpdateRequest, loader=Depends(get_selector_loader)
) -> SelectorsResponse:
    try:
        loader.save(payload.yaml)
    except SelectorValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    await register_bridge_event(
        None, "info", "selectors_reloaded", "selectors.yaml was updated via the admin panel and reloaded."
    )
    return SelectorsResponse(
        yaml=loader.get_text(),
        version=loader.version,
        path=str(loader.path),
        updated_at=loader.updated_at,
    )
