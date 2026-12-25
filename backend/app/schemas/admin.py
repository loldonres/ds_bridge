from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class AdminMe(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    created_at: datetime


# ----------------------------- Tokens --------------------------------------
class TokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    rpm_limit: int = Field(default=10, ge=1, le=600)
    rpd_limit: int = Field(default=200, ge=1, le=100000)
    allowed_models: list[str] | None = None
    expires_at: datetime | None = None


class TokenUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    rpm_limit: int | None = Field(default=None, ge=1, le=600)
    rpd_limit: int | None = Field(default=None, ge=1, le=100000)
    allowed_models: list[str] | None = None
    is_active: bool | None = None
    expires_at: datetime | None = None


class TokenOut(BaseModel):
    id: str
    name: str
    token_prefix: str
    is_active: bool
    rpm_limit: int
    rpd_limit: int
    allowed_models: list[str] | None
    expires_at: datetime | None
    last_used_at: datetime | None
    total_requests: int
    created_at: datetime


class TokenCreated(TokenOut):
    token: str


# ----------------------------- Sessions ------------------------------------
class SessionCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    display_name: str = Field(min_length=1, max_length=120)
    cooldown_seconds: float | None = Field(default=None, ge=0, le=600)
    is_enabled: bool = True


class SessionUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    cooldown_seconds: float | None = Field(default=None, ge=0, le=600)
    is_enabled: bool | None = None


class SessionOut(BaseModel):
    id: str
    slug: str
    display_name: str
    status: str
    status_reason: str | None
    is_enabled: bool
    cooldown_seconds: float
    cooldown_until: datetime | None
    total_requests: int
    consecutive_errors: int
    last_health_check_at: datetime | None
    has_storage_state: bool
    worker_running: bool = False
    last_chat_url: str | None = None
    created_at: datetime


class SessionListResponse(BaseModel):
    items: list[SessionOut]
    queue_size: int
    max_queue_size: int


class ImportStateRequest(BaseModel):
    storage_state: dict[str, Any] | str


class SessionActionResponse(BaseModel):
    ok: bool
    session: SessionOut | None = None
    detail: str | None = None


# ----------------------------- Selectors -----------------------------------
class SelectorsResponse(BaseModel):
    yaml: str
    version: int | None = None
    path: str
    updated_at: float


class SelectorsUpdateRequest(BaseModel):
    yaml: str


# ----------------------------- Logs / events -------------------------------
class LogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    token_id: str | None
    session_id: str | None
    session_slug: str | None
    requested_model: str
    mode: str
    conversation_id: str | None
    is_stream: bool
    capture_source: str | None
    status_code: int
    error_type: str | None
    error_message: str | None
    queue_wait_ms: int
    ttft_ms: int | None
    latency_ms: int
    prompt_chars: int
    completion_chars: int
    estimated_tokens: int
    created_at: datetime


class LogsPage(BaseModel):
    items: list[LogOut]
    total: int
    limit: int
    offset: int


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    session_id: str | None
    level: str
    event_type: str
    message: str
    created_at: datetime
