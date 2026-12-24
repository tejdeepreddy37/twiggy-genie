"""FastAPI application entry point for Twiggy Genie."""

import time
import uuid

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.api.routers import auth as auth_router
from app.api.routers import cart as cart_router
from app.api.routers import catalog as catalog_router
from app.api.routers import chat as chat_router
from app.api.routers import eval as eval_router
from app.api.routers import orders as orders_router
from app.api.routers import profile as profile_router
from app.config import get_settings, validate_startup_settings
from app.db.session import check_db_connection
from app.mcp import server as mcp_server
from app.observability import (
    log_transport_event,
    reset_request_id,
    sanitize_request_id,
    set_request_id,
)
from app.services.exceptions import (
    AuthenticationError,
    ConflictError,
    DomainError,
    NotFoundError,
    RestrictionViolationError,
    ValidationDomainError,
)


def _register_exception_handlers(application: FastAPI) -> None:
    @application.exception_handler(AuthenticationError)
    def _auth_error_handler(_request: Request, exc: AuthenticationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": exc.message, "code": exc.code},
            headers={"WWW-Authenticate": "Bearer"},
        )

    @application.exception_handler(NotFoundError)
    def _not_found_handler(_request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": exc.message, "code": exc.code},
        )

    @application.exception_handler(ConflictError)
    def _conflict_handler(_request: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": exc.message, "code": exc.code},
        )

    @application.exception_handler(RestrictionViolationError)
    def _restriction_handler(_request: Request, exc: RestrictionViolationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": exc.message, "code": exc.code},
        )

    @application.exception_handler(ValidationDomainError)
    def _validation_handler(_request: Request, exc: ValidationDomainError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": exc.message, "code": exc.code},
        )

    @application.exception_handler(DomainError)
    def _domain_handler(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": exc.message, "code": exc.code},
        )

    @application.exception_handler(OperationalError)
    def _db_operational_handler(_request: Request, _exc: OperationalError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "detail": "Database operation failed or timed out",
                "code": "DATABASE_TIMEOUT",
            },
        )


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    validate_startup_settings(settings)

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def _request_tracing_middleware(request: Request, call_next):
        request_id = sanitize_request_id(request.headers.get("X-Request-ID"))
        if request_id is None:
            request_id = uuid.uuid4().hex[:16]
        ctx_token = set_request_id(request_id)
        start = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                log_transport_event(
                    transport="http",
                    status="error",
                    latency_ms=(time.perf_counter() - start) * 1000.0,
                    method=request.method,
                    path=request.url.path,
                    status_code=500,
                )
                raise

            response.headers["X-Request-ID"] = request_id
            log_transport_event(
                transport="http",
                status="ok" if response.status_code < 400 else "error",
                latency_ms=(time.perf_counter() - start) * 1000.0,
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
            )
            return response
        finally:
            reset_request_id(ctx_token)

    _register_exception_handlers(application)
    application.include_router(auth_router.router)
    application.include_router(profile_router.router)
    application.include_router(eval_router.router)
    application.include_router(catalog_router.router, prefix="/api/v1")
    application.include_router(cart_router.router, prefix="/api/v1")
    application.include_router(orders_router.router, prefix="/api/v1")
    application.include_router(chat_router.router, prefix="/api/v1")
    application.include_router(mcp_server.router)

    @application.get("/health", tags=["health"])
    def health_check() -> JSONResponse:
        """Report application and PostgreSQL readiness."""
        db_ok, db_error = check_db_connection()
        if not db_ok:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "degraded",
                    "database": "unavailable",
                    "detail": db_error,
                },
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "ok",
                "database": "connected",
            },
        )

    return application


app = create_app()
