"""FastAPI application entry point for Twiggy Genie."""

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routers import auth as auth_router
from app.api.routers import eval as eval_router
from app.api.routers import profile as profile_router
from app.config import get_settings
from app.db.session import check_db_connection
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


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()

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

    _register_exception_handlers(application)
    application.include_router(auth_router.router)
    application.include_router(profile_router.router)
    application.include_router(eval_router.router)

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
