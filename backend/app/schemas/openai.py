from __future__ import annotations

import secrets
import time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.bridge.attachments import sanitize_filename, split_data_uri


class AttachmentIn(BaseModel):
    name: str = "file"
    mime: str = "application/octet-stream"
    data_base64: str


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: Literal["system", "user", "assistant", "tool", "developer"]
    content: str | list[dict[str, Any]] | None = None
    name: str | None = None
    attachments: list[dict[str, str]] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _extract_attachments(cls, data: Any) -> Any:
        if not isinstance(data, dict) or not isinstance(data.get("content"), list):
            return data
        texts: list[str] = []
        extracted: list[dict[str, str]] = []
        for item in data["content"]:
            if isinstance(item, str):
                texts.append(item)
                continue
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or "")
            if item_type in ("text", "input_text", "output_text"):
                text = item.get("text")
                if isinstance(text, str):
                    texts.append(text)
            elif item_type == "image_url":
                image = item.get("image_url")
                url = image.get("url") if isinstance(image, dict) else image
                if isinstance(url, str):
                    try:
                        name, mime, b64 = split_data_uri(url, default_mime="image/png", default_name="image.png")
                        extracted.append({"name": sanitize_filename(name, "image.png"), "mime": mime, "data_base64": b64})
                    except ValueError:
                        pass
            elif item_type in ("file", "input_file"):
                file_obj = item.get("file") if isinstance(item.get("file"), dict) else item
                filename = str(file_obj.get("filename") or file_obj.get("name") or "file")
                file_data = file_obj.get("file_data") or file_obj.get("data")
                if isinstance(file_data, str) and file_data.strip():
                    mime_value = str(file_obj.get("mime") or file_obj.get("mime_type") or "application/octet-stream")
                    if file_data.startswith("data:"):
                        try:
                            name, mime, b64 = split_data_uri(file_data, default_mime=mime_value, default_name=filename)
                        except ValueError:
                            continue
                    else:
                        name, mime, b64 = filename, mime_value, file_data
                    extracted.append(
                        {"name": sanitize_filename(name, "file"), "mime": str(mime), "data_base64": b64}
                    )
            else:
                text = item.get("text")
                if isinstance(text, str):
                    texts.append(text)
        updated = {key: value for key, value in data.items() if key != "content"}
        updated["content"] = "\n".join(texts)
        existing = data.get("attachments")
        existing_list = list(existing) if isinstance(existing, list) else []
        updated["attachments"] = existing_list + extracted
        return updated

    @field_validator("content", mode="before")
    @classmethod
    def _normalize_content(cls, value: Any) -> Any:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            parts: list[str] = []
            for item in value:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    text = item.get("text")
                    if isinstance(text, str):
                        parts.append(text)
            return "\n".join(parts)
        return str(value)


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = "deepseek-chat"
    messages: list[ChatMessage] = Field(min_length=1)
    stream: bool = False
    attachments: list[AttachmentIn] | None = None
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    stop: str | list[str] | None = None
    user: str | None = None


class Usage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class ChatCompletionMessage(BaseModel):
    role: str = "assistant"
    content: str
    reasoning_content: str | None = None


class Choice(BaseModel):
    index: int = 0
    message: ChatCompletionMessage
    finish_reason: str | None = "stop"


class ChatCompletionResponse(BaseModel):
    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: list[Choice]
    usage: Usage


class ModelObject(BaseModel):
    id: str
    object: str = "model"
    created: int
    owned_by: str = "deepseek-web-bridge"


class ModelList(BaseModel):
    object: str = "list"
    data: list[ModelObject]


class ChunkDelta(BaseModel):
    role: str | None = None
    content: str | None = None
    reasoning_content: str | None = None


class ChunkChoice(BaseModel):
    index: int = 0
    delta: ChunkDelta
    finish_reason: str | None = None


class ChatCompletionChunk(BaseModel):
    id: str
    object: str = "chat.completion.chunk"
    created: int
    model: str
    choices: list[ChunkChoice]


# ---------------------------------------------------------------------------
# Model registry
# ---------------------------------------------------------------------------
MODEL_CATALOG: list[tuple[str, str]] = [
    ("deepseek-chat", "chat"),
    ("deepseek-reasoner", "reasoner"),
    ("deepseek-web", "web"),
]
MODEL_CREATED = 1734950000

MODEL_ALIASES: dict[str, str] = {
    "deepseek-chat": "deepseek-chat",
    "deepseek-v3": "deepseek-chat",
    "deepseek-reasoner": "deepseek-reasoner",
    "deepseek-r1": "deepseek-reasoner",
    "deepseek-web": "deepseek-web",
}


def resolve_model(requested: str) -> tuple[str, str] | None:
    """Return (canonical_model, mode) or None when model is unknown."""
    canonical = MODEL_ALIASES.get(requested)
    if canonical is None:
        return None
    mode = dict(MODEL_CATALOG)[canonical]
    return canonical, mode


def list_model_objects() -> list[ModelObject]:
    return [
        ModelObject(id=model_id, created=MODEL_CREATED) for model_id, _mode in MODEL_CATALOG
    ]


# ---------------------------------------------------------------------------
# Builders and helpers
# ---------------------------------------------------------------------------
def new_completion_id() -> str:
    return f"chatcmpl-dsb-{secrets.token_hex(4)}"


def now_ts() -> int:
    return int(time.time())


def estimate_tokens(chars: int) -> int:
    if chars <= 0:
        return 0
    return max(1, chars // 4)


def build_completion(
    *,
    completion_id: str,
    created: int,
    model: str,
    content: str,
    reasoning_content: str | None,
    prompt_chars: int,
    finish_reason: str = "stop",
) -> dict[str, Any]:
    completion_chars = len(content) + len(reasoning_content or "")
    prompt_tokens = estimate_tokens(prompt_chars)
    completion_tokens = estimate_tokens(completion_chars)
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if reasoning_content is not None:
        message["reasoning_content"] = reasoning_content
    return {
        "id": completion_id,
        "object": "chat.completion",
        "created": created,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def build_chunk(
    *,
    completion_id: str,
    created: int,
    model: str,
    delta: dict[str, Any],
    finish_reason: str | None = None,
) -> dict[str, Any]:
    return {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }
