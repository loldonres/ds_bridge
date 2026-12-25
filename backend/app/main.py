from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.admin import auth as admin_auth
from app.api.admin import logs as admin_logs
from app.api.admin import metrics as admin_metrics
from app.api.admin import selectors as admin_selectors
from app.api.admin import sessions as admin_sessions
from app.api.admin import tokens as admin_tokens
from app.api.admin.sessions import shutdown_manual_tasks
from app.api.v1 import chat as v1_chat
from app.api.v1 import models as v1_models
from app.bridge.pool import SessionPoolManager
from app.bridge.selector_loader import SelectorLoader
from app.bridge.worker import DeepSeekBridgeWorker
from app.config import Settings, get_settings
from app.core.errors import OpenAIError
from app.core.rate_limiter import RateLimiter
from app.core.telemetry import TelemetryLogger
from app.db.seed import seed_database
from app.db.session import dispose_engine
from app.services.bridge_service import BridgeService
from app.services.session_service import (
    decrypt_storage_state,
    make_state_callback,
    reset_transient_statuses,
)

logger = logging.getLogger("app.main")


def frontend_dist_path() -> Path:
    """Locate the built dashboard in source checkouts and PyInstaller bundles."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and meipass:
        candidates.append(Path(meipass) / "frontend" / "dist")
        candidates.append(Path(sys.executable).resolve().parent / "frontend" / "dist")
    candidates.append(Path(__file__).resolve().parents[2] / "frontend" / "dist")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[-1]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logging.basicConfig(
            level=getattr(logging, settings.log_level.upper(), logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        await seed_database(settings)
        await reset_transient_statuses()

        selector_loader = SelectorLoader()
        rate_limiter = RateLimiter(settings.redis_url)
        telemetry = TelemetryLogger()
        telemetry.start()

        def worker_factory(row) -> DeepSeekBridgeWorker:
            return DeepSeekBridgeWorker(
                session_id=row.id,
                slug=row.slug,
                display_name=row.display_name,
                storage_state=decrypt_storage_state(row),
                base_url=selector_loader.effective_base_url(),
                selectors_loader=selector_loader,
                headless=settings.playwright_headless,
                generation_timeout=settings.generation_timeout_seconds,
                cooldown_seconds=row.cooldown_seconds,
                is_enabled=row.is_enabled,
            )

        pool = SessionPoolManager(
            worker_factory=worker_factory,
            selectors_loader=selector_loader,
            settings=settings,
            on_state_change=make_state_callback(),
        )
        app.state.settings = settings
        app.state.selector_loader = selector_loader
        app.state.rate_limiter = rate_limiter
        app.state.telemetry = telemetry
        app.state.pool = pool
        app.state.bridge_service = BridgeService(
            pool=pool,
            telemetry=telemetry,
            rate_limiter=rate_limiter,
            settings=settings,
        )
        logger.info("DeepSeek Web-to-API Bridge started (env=%s)", settings.app_env)
        try:
            yield
        finally:
            logger.info("Shutting down bridge pool and telemetry...")
            await shutdown_manual_tasks()
            await pool.shutdown()
            await telemetry.stop()
            await dispose_engine()

    app = FastAPI(
        title="DeepSeek Web-to-API Bridge",
        description="OpenAI-compatible API over a personal chat.deepseek.com web session.",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-Bridge-Request-Id",
            "X-Bridge-Session",
            "X-Bridge-Mode",
            "X-Bridge-Source",
            "X-Bridge-Queue-Wait-Ms",
            "X-Bridge-Conversation-Id",
        ],
    )

    @app.exception_handler(OpenAIError)
    async def openai_error_handler(_request: Request, exc: OpenAIError) -> JSONResponse:
        return exc.to_response()

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        if request.url.path.startswith("/v1/"):
            details = "; ".join(
                f"{'.'.join(str(part) for part in error.get('loc', []))}: {error.get('msg', 'invalid value')}"
                for error in exc.errors()
            )
            return JSONResponse(
                status_code=400,
                content={
                    "error": {
                        "message": f"Invalid request: {details}",
                        "type": "invalid_request_error",
                        "param": None,
                        "code": "invalid_request",
                    }
                },
            )
        return JSONResponse(status_code=422, content={"detail": exc.errors()})

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "deepseek-web-bridge"}

    app.include_router(v1_models.router, prefix="/v1")
    app.include_router(v1_chat.router, prefix="/v1")
    app.include_router(admin_auth.router, prefix="/api/admin")
    app.include_router(admin_tokens.router, prefix="/api/admin")
    app.include_router(admin_sessions.router, prefix="/api/admin")
    app.include_router(admin_selectors.router, prefix="/api/admin")
    app.include_router(admin_logs.router, prefix="/api/admin")
    app.include_router(admin_metrics.router, prefix="/api/admin")

    # Built web dashboard (frontend/dist) is served by the backend itself, so the
    # panel works inside the desktop setup tool (WebView2) without a dev server.
    frontend_dist = frontend_dist_path()
    if frontend_dist.is_dir():
        assets_dir = frontend_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")
        dist_root = frontend_dist.resolve()

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith(("api/", "v1/")):
                raise HTTPException(status_code=404, detail="Not Found")
            if full_path:
                candidate = (dist_root / full_path).resolve()
                if candidate.is_file() and str(candidate).startswith(str(dist_root)):
                    return FileResponse(candidate)
            return FileResponse(dist_root / "index.html")

    return app


app = create_app()
