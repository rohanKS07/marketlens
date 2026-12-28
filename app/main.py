"""MarketLens FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.routes import router as api_router
from app.config import Settings, get_settings, redact_secrets
from app.models import ApiErrorResponse
from app.providers.manager import ProviderManager
from app.services.rate_limiter import SlidingWindowRateLimiter

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

logger = logging.getLogger(__name__)


def create_app(
    *,
    settings: Settings | None = None,
    provider_manager: ProviderManager | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        mgr = provider_manager or ProviderManager(cfg)
        app.state.provider_manager = mgr
        app.state.settings = cfg
        app.state.client_limiter = SlidingWindowRateLimiter(cfg.client_rate_limit_rpm, 60.0)
        logger.info(
            "MarketLens v%s started | provider=%s | demo=%s | llm=%s",
            __version__,
            mgr.active_provider_id,
            mgr.is_demo_mode(),
            cfg.has_llm_config(),
        )
        try:
            yield
        finally:
            await mgr.aclose()

    app = FastAPI(
        title="MarketLens Stock-Analysis API",
        description=(
            "Evidence-based informational stock research API separating verified "
            "observations, cautious analysis, and explicit uncertainty."
        ),
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )

    # Restrict CORS to configured origins only
    origins = cfg.get_allowed_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "HEAD", "OPTIONS"],
            allow_headers=["Accept", "Content-Type"],
        )

    @app.middleware("http")
    async def security_and_throttle_middleware(request: Request, call_next):
        # Client IP throttling on API endpoints (skip static assets & health)
        path = request.url.path
        if path.startswith("/api/") and path != "/api/health":
            client_ip = request.client.host if request.client else "unknown"
            limiter: SlidingWindowRateLimiter = request.app.state.client_limiter
            allowed, retry_after = limiter.allow(client_ip)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content=ApiErrorResponse(
                        error_code="client_rate_limited",
                        message="Too many requests. Please slow down and try again shortly.",
                        retry_after_seconds=retry_after,
                    ).model_dump(exclude_none=True),
                    headers={"Retry-After": str(retry_after)},
                )

        response = await call_next(request)

        # Defensive security headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "font-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self';"
        )
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException):
        if isinstance(exc.detail, dict) and "error_code" in exc.detail:
            return JSONResponse(status_code=exc.status_code, content=exc.detail)
        return JSONResponse(
            status_code=exc.status_code,
            content=ApiErrorResponse(
                error_code=f"http_{exc.status_code}",
                message=redact_secrets(str(exc.detail), cfg.secret_values()),
            ).model_dump(exclude_none=True),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError):
        safe_errors = []
        for err in exc.errors()[:5]:
            loc = ".".join(str(part) for part in err.get("loc", []))
            safe_errors.append({"field": loc, "issue": str(err.get("msg", "Invalid value"))})
        return JSONResponse(
            status_code=400,
            content=ApiErrorResponse(
                error_code="invalid_request",
                message="Request parameters failed validation.",
                details={"errors": safe_errors},
            ).model_dump(exclude_none=True),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled error: %s", redact_secrets(str(exc), cfg.secret_values()))
        return JSONResponse(
            status_code=500,
            content=ApiErrorResponse(
                error_code="internal_server_error",
                message="An unexpected server error occurred. Please try again later.",
            ).model_dump(exclude_none=True),
        )

    app.include_router(api_router)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/", include_in_schema=False)
        async def serve_index():
            return FileResponse(STATIC_DIR / "index.html")

        @app.get("/stock/{full_path:path}", include_in_schema=False)
        async def serve_stock_spa(full_path: str):
            return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
