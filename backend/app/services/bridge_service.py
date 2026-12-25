from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any

from fastapi import Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge.attachments import Attachment, decode_attachment
from app.bridge.pool import PoolFull, PoolTimeout, SessionPoolManager, SessionUnavailable
from app.bridge.prompt_formatter import format_messages, last_user_message
from app.bridge.text_normalizer import BulletListNormalizer, normalize_list_bullets
from app.bridge.worker import BridgeWorkerError
from app.config import Settings, get_settings
from app.core.errors import (
    OpenAIError,
    model_not_found_error,
    queue_full_error,
    queue_timeout_error,
    session_needs_attention_error,
)
from app.core.rate_limiter import RateLimiter
from app.core.telemetry import TelemetryLogger
from app.db.models import ApiToken, ChatConversation, utcnow
from app.db.session import AsyncSessionLocal
from app.schemas.openai import (
    ChatCompletionRequest,
    build_chunk,
    build_completion,
    estimate_tokens,
    new_completion_id,
    now_ts,
    resolve_model,
)
from app.services.token_service import TokenContext

logger = logging.getLogger("bridge.service")

ERROR_STATUS: dict[str, int] = {
    "login_required": 503,
    "challenge_detected": 503,
    "rate_limited": 429,
    "generation_timeout": 504,
    "selector_error": 502,
    "worker_error": 502,
}


def map_worker_error(exc: BridgeWorkerError) -> tuple[int, str, str]:
    """Return (status_code, openai_code, message)."""
    if exc.code in ("login_required", "challenge_detected"):
        return (
            503,
            "session_needs_attention",
            "DeepSeek session requires manual login or verification.",
        )
    if exc.code == "rate_limited":
        return 429, "rate_limited", "DeepSeek session is temporarily rate limited. Retry later."
    if exc.code == "generation_timeout":
        return 504, "generation_timeout", exc.message
    if exc.code == "selector_error":
        return 502, "selector_error", exc.message
    return 502, "bridge_error", exc.message


def _ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


class BridgeService:
    def __init__(
        self,
        *,
        pool: SessionPoolManager,
        telemetry: TelemetryLogger,
        rate_limiter: RateLimiter,
        settings: Settings | None = None,
    ) -> None:
        self.pool = pool
        self.telemetry = telemetry
        self.rate_limiter = rate_limiter
        self.settings = settings or get_settings()

    # ------------------------------------------------------------------ conversations
    async def _resolve_prompt(
        self,
        db: AsyncSession,
        token_id: str,
        header_id: str | None,
        new_chat: bool,
        messages: list[Any],
        mode: str,
        client_ip: str | None,
    ) -> tuple[str, str, ChatConversation | None, bool]:
        """Return (conversation_id, prompt, existing, force_new_remote).

        * With ``X-Conversation-Id`` the bridge continues that conversation
          (or starts it if it does not exist yet).
        * Without the header, every request from the same API token and client
          IP shares one persistent conversation, so all messages go into one
          DeepSeek chat.
        * ``X-New-Chat: true`` starts a new DeepSeek chat (the conversation id
          stays the same for the default IP conversation or the explicit one).
        """
        candidate_id = (header_id or "").strip()[:36]
        if candidate_id:
            if new_chat:
                found = await db.get(ChatConversation, candidate_id)
                if found is not None and found.token_id != token_id:
                    candidate_id = str(uuid.uuid4())
                return candidate_id, format_messages(messages), None, True
            found = await db.get(ChatConversation, candidate_id)
            if found is not None and found.token_id == token_id:
                return candidate_id, last_user_message(messages), found, False
            if found is None:
                return candidate_id, format_messages(messages), None, False
            # The conversation belongs to another API token: never reuse it.
            return str(uuid.uuid4()), format_messages(messages), None, False

        ip_key = client_ip or "unknown"
        default_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"dsb-default-chat:{token_id}:{ip_key}"))
        found = await db.get(ChatConversation, default_id)
        if found is not None and found.token_id == token_id:
            if new_chat:
                return default_id, format_messages(messages), None, True
            return default_id, last_user_message(messages), found, False
        return default_id, format_messages(messages), None, False

    async def _finalize_conversation(self, ctx: dict[str, Any], remote_url: str | None) -> None:
        try:
            async with AsyncSessionLocal() as db:
                row = await db.get(ChatConversation, ctx["conversation_id"])
                if row is not None:
                    if row.token_id == ctx["token_id"]:
                        row.message_count += 1
                        row.last_used_at = utcnow()
                        row.mode = ctx["mode"]
                        if remote_url:
                            row.remote_chat_url = remote_url[:512]
                        await db.commit()
                    return
                db.add(
                    ChatConversation(
                        id=ctx["conversation_id"],
                        token_id=ctx["token_id"],
                        session_id=ctx["session_id"],
                        remote_chat_url=(remote_url or self.settings.deepseek_base_url)[:512],
                        mode=ctx["mode"],
                        message_count=1,
                        last_used_at=utcnow(),
                        created_at=utcnow(),
                    )
                )
                try:
                    await db.commit()
                except Exception:
                    await db.rollback()
        except Exception as exc:  # pragma: no cover - defensive
            logger.error("Failed to persist conversation %s: %s", ctx.get("conversation_id"), exc)

    # ------------------------------------------------------------------ headers / logs
    def _bridge_headers(
        self,
        *,
        completion_id: str,
        slug: str,
        mode: str,
        source: str,
        queue_wait_ms: int,
        conversation_id: str,
    ) -> dict[str, str]:
        return {
            "X-Bridge-Request-Id": completion_id,
            "X-Bridge-Session": slug,
            "X-Bridge-Mode": mode,
            "X-Bridge-Source": source,
            "X-Bridge-Queue-Wait-Ms": str(queue_wait_ms),
            "X-Bridge-Conversation-Id": conversation_id,
        }

    def _enqueue_log(
        self,
        *,
        request_id: str,
        token_id: str,
        session_id: str | None,
        session_slug: str | None,
        model: str,
        mode: str,
        conversation_id: str | None,
        is_stream: bool,
        capture_source: str | None,
        status_code: int,
        error_type: str | None,
        error_message: str | None,
        queue_wait_ms: int,
        ttft_ms: int | None,
        latency_ms: int,
        prompt_chars: int,
        completion_chars: int,
    ) -> None:
        self.telemetry.enqueue(
            {
                "id": request_id,
                "token_id": token_id,
                "session_id": session_id,
                "session_slug": session_slug,
                "requested_model": model,
                "mode": mode,
                "conversation_id": conversation_id,
                "is_stream": is_stream,
                "capture_source": capture_source,
                "status_code": status_code,
                "error_type": error_type,
                "error_message": error_message,
                "queue_wait_ms": queue_wait_ms,
                "ttft_ms": ttft_ms,
                "latency_ms": latency_ms,
                "prompt_chars": prompt_chars,
                "completion_chars": completion_chars,
                "estimated_tokens": estimate_tokens(prompt_chars + completion_chars),
                "created_at": utcnow(),
            }
        )

    def _enqueue_early_error_log(
        self,
        *,
        request_id: str,
        token_id: str,
        model: str,
        mode: str,
        conversation_id: str | None,
        is_stream: bool,
        status_code: int,
        error_type: str,
        error_message: str,
        queue_wait_ms: int,
        latency_ms: int,
        prompt_chars: int,
    ) -> None:
        self._enqueue_log(
            request_id=request_id,
            token_id=token_id,
            session_id=None,
            session_slug=None,
            model=model,
            mode=mode,
            conversation_id=conversation_id,
            is_stream=is_stream,
            capture_source=None,
            status_code=status_code,
            error_type=error_type,
            error_message=error_message[:500],
            queue_wait_ms=queue_wait_ms,
            ttft_ms=None,
            latency_ms=latency_ms,
            prompt_chars=prompt_chars,
            completion_chars=0,
        )

    # ------------------------------------------------------------------ worker errors
    async def _handle_worker_error(self, worker: Any, exc: BridgeWorkerError) -> None:
        if exc.code in ("login_required", "challenge_detected"):
            await self.pool.mark_needs_attention(worker, exc.code)
            await self.pool.release(worker, ok=False)
        elif exc.code == "rate_limited":
            await self.pool.mark_rate_limited(worker, 60.0)
            await self.pool.release(worker, ok=False)
        else:
            await self.pool.release(worker, ok=False)

    def _collect_attachments(self, request: ChatCompletionRequest) -> list[Attachment]:
        raw: list[dict[str, Any]] = []
        for message in request.messages:
            if message.role == "user" and message.attachments:
                raw.extend(message.attachments)
        if request.attachments:
            raw.extend(item.model_dump() for item in request.attachments)
        attachments: list[Attachment] = []
        total_bytes = 0
        for item in raw:
            name = str(item.get("name") or "file")
            mime = item.get("mime") or "application/octet-stream"
            data_base64 = str(item.get("data_base64") or "")
            if not data_base64.strip():
                continue
            try:
                attachment = decode_attachment(name, str(mime), data_base64)
            except ValueError as exc:
                raise OpenAIError(
                    f"Invalid attachment '{name}': {exc}",
                    status_code=400,
                    type="invalid_request_error",
                    code="invalid_attachment",
                    param="attachments",
                ) from None
            if len(attachment.data) > 10 * 1024 * 1024:
                raise OpenAIError(
                    f"Attachment '{attachment.name}' is too large (max 10 MB per file).",
                    status_code=400,
                    type="invalid_request_error",
                    code="attachment_too_large",
                    param="attachments",
                )
            total_bytes += len(attachment.data)
            attachments.append(attachment)
        if total_bytes > 30 * 1024 * 1024:
            raise OpenAIError(
                "Total size of attachments exceeds 30 MB.",
                status_code=400,
                type="invalid_request_error",
                code="attachment_too_large",
                param="attachments",
            )
        return attachments

    # ------------------------------------------------------------------ public entrypoint
    async def chat_completion(
        self,
        *,
        request: ChatCompletionRequest,
        token: TokenContext,
        db: AsyncSession,
        x_conversation_id: str | None = None,
        x_new_chat: bool = False,
        client_ip: str | None = None,
    ) -> Response:
        request_start = time.monotonic()

        resolved = resolve_model(request.model)
        if resolved is None:
            raise model_not_found_error(request.model)
        canonical_model, mode = resolved
        if token.allowed_models is not None and (
            canonical_model not in token.allowed_models and request.model not in token.allowed_models
        ):
            raise OpenAIError(
                f"The model '{request.model}' is not allowed for this API key.",
                status_code=403,
                type="invalid_request_error",
                code="model_not_allowed",
                param="model",
            )

        rate = await self.rate_limiter.check(
            f"token:{token.id}", rpm_limit=token.rpm_limit, rpd_limit=token.rpd_limit
        )
        if not rate.allowed:
            raise OpenAIError(
                "Rate limit exceeded for this API key." + (" Daily limit reached." if rate.reason == "rpd" else ""),
                status_code=429,
                type="rate_limit_error",
                code="rate_limit_exceeded",
                headers={"Retry-After": str(rate.retry_after)},
            )

        global_rate = await self.rate_limiter.check(
            "global",
            rpm_limit=self.settings.global_rate_limit_rpm,
            rph_limit=self.settings.global_rate_limit_rph,
            rpd_limit=self.settings.global_rate_limit_rpd,
        )
        if not global_rate.allowed:
            window_names = {"rpm": "per minute", "rph": "per hour", "rpd": "per day"}
            window_name = window_names.get(global_rate.reason or "rpm", "rate limit")
            raise OpenAIError(
                f"Global request limit exceeded ({window_name}). "
                "The limit protects the DeepSeek account from restrictions. Retry later.",
                status_code=429,
                type="rate_limit_error",
                code="rate_limit_exceeded",
                headers={"Retry-After": str(global_rate.retry_after)},
            )

        await db.execute(
            update(ApiToken)
            .where(ApiToken.id == token.id)
            .values(last_used_at=utcnow(), total_requests=ApiToken.total_requests + 1)
        )
        await db.commit()

        conversation_id, prompt, existing, force_new_remote = await self._resolve_prompt(
            db, token.id, x_conversation_id, x_new_chat, request.messages, mode, client_ip
        )
        attachments = self._collect_attachments(request)
        prompt_chars = len(prompt)
        completion_id = new_completion_id()
        created = now_ts()

        acquire_start = time.monotonic()
        try:
            acquired = await self.pool.acquire()
        except SessionUnavailable as exc:
            latency_ms = _ms(request_start)
            queue_wait_ms = _ms(acquire_start)
            error_type = exc.reason if exc.reason in ("login_required", "challenge_detected") else "session_unavailable"
            self._enqueue_early_error_log(
                request_id=completion_id,
                token_id=token.id,
                model=canonical_model,
                mode=mode,
                conversation_id=conversation_id,
                is_stream=request.stream,
                status_code=503,
                error_type=error_type,
                error_message=exc.message,
                queue_wait_ms=queue_wait_ms,
                latency_ms=latency_ms,
                prompt_chars=prompt_chars,
            )
            if exc.reason in ("login_required", "challenge_detected"):
                raise session_needs_attention_error() from None
            raise OpenAIError(
                exc.message, status_code=503, type="bridge_error", code="session_unavailable"
            ) from None
        except PoolTimeout:
            self._enqueue_early_error_log(
                request_id=completion_id,
                token_id=token.id,
                model=canonical_model,
                mode=mode,
                conversation_id=conversation_id,
                is_stream=request.stream,
                status_code=503,
                error_type="queue_timeout",
                error_message="Timed out while waiting for a free DeepSeek session worker.",
                queue_wait_ms=_ms(acquire_start),
                latency_ms=_ms(request_start),
                prompt_chars=prompt_chars,
            )
            raise queue_timeout_error() from None
        except PoolFull:
            self._enqueue_early_error_log(
                request_id=completion_id,
                token_id=token.id,
                model=canonical_model,
                mode=mode,
                conversation_id=conversation_id,
                is_stream=request.stream,
                status_code=429,
                error_type="queue_full",
                error_message="Bridge queue is full. Retry later.",
                queue_wait_ms=_ms(acquire_start),
                latency_ms=_ms(request_start),
                prompt_chars=prompt_chars,
            )
            raise queue_full_error() from None

        worker = acquired.worker
        ctx: dict[str, Any] = {
            "completion_id": completion_id,
            "created": created,
            "model": canonical_model,
            "mode": mode,
            "token_id": token.id,
            "session_id": worker.session_id,
            "worker_slug": getattr(worker, "slug", None),
            "conversation_id": conversation_id,
            "existing": existing,
            "force_new_remote": force_new_remote,
            "is_stream": request.stream,
            "prompt_chars": prompt_chars,
            "queue_wait_ms": acquired.queue_wait_ms,
            "request_start": request_start,
            "worker": worker,
            "prompt": prompt,
            "attachments": attachments,
            "chat_url": existing.remote_chat_url if existing is not None else None,
        }
        if request.stream:
            return self._stream_response(ctx)
        return await self._non_stream_response(ctx)

    # ------------------------------------------------------------------ non-streaming
    async def _non_stream_response(self, ctx: dict[str, Any]) -> Response:
        worker = ctx["worker"]
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        error: BridgeWorkerError | None = None
        source: str | None = None
        ttft_ms: int | None = None
        released = False

        try:
            async for delta in worker.generate(
                ctx["prompt"], ctx["mode"], ctx["chat_url"], ctx.get("attachments")
            ):
                if delta.kind == "reasoning":
                    reasoning_parts.append(delta.text)
                else:
                    content_parts.append(delta.text)
            source = getattr(worker, "last_source", None) or "network_sse"
            ttft_ms = getattr(worker, "last_ttft_ms", None)
        except BridgeWorkerError as exc:
            error = exc
            source = getattr(worker, "last_source", None)
            await self._handle_worker_error(worker, exc)
            released = True
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected worker failure: %s", exc)
            error = BridgeWorkerError("worker_error", "Unexpected bridge error")
            await self.pool.release(worker, ok=False)
            released = True
        else:
            await self.pool.release(worker, ok=True)
            released = True
        finally:
            if not released:
                try:
                    await self.pool.release(worker, ok=False)
                except Exception:
                    pass

        latency_ms = _ms(ctx["request_start"])
        completion_chars = len("".join(content_parts)) + len("".join(reasoning_parts))

        if error is not None:
            status_code, code, message = map_worker_error(error)
            self._enqueue_log(
                request_id=ctx["completion_id"],
                token_id=ctx["token_id"],
                session_id=ctx["session_id"],
                session_slug=ctx["worker_slug"],
                model=ctx["model"],
                mode=ctx["mode"],
                conversation_id=ctx["conversation_id"],
                is_stream=False,
                capture_source=source,
                status_code=status_code,
                error_type=error.code,
                error_message=error.message[:500],
                queue_wait_ms=ctx["queue_wait_ms"],
                ttft_ms=ttft_ms,
                latency_ms=latency_ms,
                prompt_chars=ctx["prompt_chars"],
                completion_chars=completion_chars,
            )
            headers = {"Retry-After": "60"} if code == "rate_limited" else {}
            raise OpenAIError(message, status_code=status_code, type="bridge_error", code=code, headers=headers)

        content = normalize_list_bullets("".join(content_parts))
        reasoning = "".join(reasoning_parts)
        await self._finalize_conversation(ctx, getattr(worker, "last_chat_url", None))
        self._enqueue_log(
            request_id=ctx["completion_id"],
            token_id=ctx["token_id"],
            session_id=ctx["session_id"],
            session_slug=ctx["worker_slug"],
            model=ctx["model"],
            mode=ctx["mode"],
            conversation_id=ctx["conversation_id"],
            is_stream=False,
            capture_source=source,
            status_code=200,
            error_type=None,
            error_message=None,
            queue_wait_ms=ctx["queue_wait_ms"],
            ttft_ms=ttft_ms,
            latency_ms=latency_ms,
            prompt_chars=ctx["prompt_chars"],
            completion_chars=completion_chars,
        )
        body = build_completion(
            completion_id=ctx["completion_id"],
            created=ctx["created"],
            model=ctx["model"],
            content=content,
            reasoning_content=reasoning if reasoning else None,
            prompt_chars=ctx["prompt_chars"],
        )
        headers = self._bridge_headers(
            completion_id=ctx["completion_id"],
            slug=ctx["worker_slug"] or "",
            mode=ctx["mode"],
            source=source or "network_sse",
            queue_wait_ms=ctx["queue_wait_ms"],
            conversation_id=ctx["conversation_id"],
        )
        return JSONResponse(content=body, headers=headers)

    # ------------------------------------------------------------------ streaming
    def _stream_response(self, ctx: dict[str, Any]) -> Response:
        worker = ctx["worker"]
        headers = self._bridge_headers(
            completion_id=ctx["completion_id"],
            slug=ctx["worker_slug"] or "",
            mode=ctx["mode"],
            source="auto",
            queue_wait_ms=ctx["queue_wait_ms"],
            conversation_id=ctx["conversation_id"],
        )
        headers["Cache-Control"] = "no-cache"
        headers["X-Accel-Buffering"] = "no"

        async def event_generator():
            content_parts: list[str] = []
            reasoning_parts: list[str] = []
            bullet_normalizer = BulletListNormalizer()
            released = False
            source: str | None = None
            ttft_ms: int | None = None
            error: BridgeWorkerError | None = None

            try:
                yield _sse(
                    build_chunk(
                        completion_id=ctx["completion_id"],
                        created=ctx["created"],
                        model=ctx["model"],
                        delta={"role": "assistant"},
                    )
                )
                try:
                    async for delta in worker.generate(
                        ctx["prompt"], ctx["mode"], ctx["chat_url"], ctx.get("attachments")
                    ):
                        if delta.kind == "reasoning":
                            reasoning_parts.append(delta.text)
                            chunk_delta: dict[str, Any] = {"reasoning_content": delta.text}
                        else:
                            content_parts.append(delta.text)
                            normalized = bullet_normalizer.feed(delta.text)
                            if not normalized:
                                continue
                            chunk_delta = {"content": normalized}
                        yield _sse(
                            build_chunk(
                                completion_id=ctx["completion_id"],
                                created=ctx["created"],
                                model=ctx["model"],
                                delta=chunk_delta,
                            )
                        )
                    tail = bullet_normalizer.flush()
                    if tail:
                        yield _sse(
                            build_chunk(
                                completion_id=ctx["completion_id"],
                                created=ctx["created"],
                                model=ctx["model"],
                                delta={"content": tail},
                            )
                        )
                    source = getattr(worker, "last_source", None) or "network_sse"
                    ttft_ms = getattr(worker, "last_ttft_ms", None)
                    await self.pool.release(worker, ok=True)
                    released = True
                except BridgeWorkerError as exc:
                    error = exc
                    source = getattr(worker, "last_source", None)
                    await self._handle_worker_error(worker, exc)
                    released = True
                except Exception as exc:  # pragma: no cover - defensive
                    logger.exception("Unexpected worker failure during stream: %s", exc)
                    error = BridgeWorkerError("worker_error", "Unexpected bridge error")
                    await self.pool.release(worker, ok=False)
                    released = True

                if error is not None:
                    _status_code, code, message = map_worker_error(error)
                    yield _sse(
                        {
                            "error": {
                                "message": message,
                                "type": "bridge_error",
                                "param": None,
                                "code": code,
                            }
                        }
                    )
                    yield "data: [DONE]\n\n"
                else:
                    yield _sse(
                        build_chunk(
                            completion_id=ctx["completion_id"],
                            created=ctx["created"],
                            model=ctx["model"],
                            delta={},
                            finish_reason="stop",
                        )
                    )
                    yield "data: [DONE]\n\n"
                    await self._finalize_conversation(ctx, getattr(worker, "last_chat_url", None))
            except asyncio.CancelledError:
                raise
            finally:
                if not released:
                    try:
                        await self.pool.release(worker, ok=False)
                    except Exception:
                        pass
                latency_ms = _ms(ctx["request_start"])
                completion_chars = len("".join(content_parts)) + len("".join(reasoning_parts))
                if error is not None:
                    status_code, _code, _message = map_worker_error(error)
                    self._enqueue_log(
                        request_id=ctx["completion_id"],
                        token_id=ctx["token_id"],
                        session_id=ctx["session_id"],
                        session_slug=ctx["worker_slug"],
                        model=ctx["model"],
                        mode=ctx["mode"],
                        conversation_id=ctx["conversation_id"],
                        is_stream=True,
                        capture_source=source,
                        status_code=status_code,
                        error_type=error.code,
                        error_message=error.message[:500],
                        queue_wait_ms=ctx["queue_wait_ms"],
                        ttft_ms=ttft_ms,
                        latency_ms=latency_ms,
                        prompt_chars=ctx["prompt_chars"],
                        completion_chars=completion_chars,
                    )
                else:
                    self._enqueue_log(
                        request_id=ctx["completion_id"],
                        token_id=ctx["token_id"],
                        session_id=ctx["session_id"],
                        session_slug=ctx["worker_slug"],
                        model=ctx["model"],
                        mode=ctx["mode"],
                        conversation_id=ctx["conversation_id"],
                        is_stream=True,
                        capture_source=source,
                        status_code=200,
                        error_type=None,
                        error_message=None,
                        queue_wait_ms=ctx["queue_wait_ms"],
                        ttft_ms=ttft_ms,
                        latency_ms=latency_ms,
                        prompt_chars=ctx["prompt_chars"],
                        completion_chars=completion_chars,
                    )

        return StreamingResponse(event_generator(), media_type="text/event-stream", headers=headers)
