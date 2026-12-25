"""Competition evaluation token endpoint with gating and per-process rate limiting."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_auth_service, get_db_tx
from app.config import get_settings
from app.rate_limit import PerProcessSlidingWindowLimiter
from app.schemas.eval import EvalTokenRequest, EvalTokenResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/eval", tags=["eval"])

_eval_rate_limiter = PerProcessSlidingWindowLimiter(window_seconds=60.0)


def _require_eval_enabled_and_within_rate_limit(request: Request) -> None:
    settings = get_settings()
    if not settings.enable_eval_endpoints:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not found",
        )
    client_ip = request.client.host if request.client is not None else "unknown"
    if not _eval_rate_limiter.allow(
        client_ip,
        limit=settings.eval_rate_limit_per_minute,
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Evaluation token rate limit exceeded",
        )


@router.post(
    "/token",
    response_model=EvalTokenResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(_require_eval_enabled_and_within_rate_limit)],
)
def issue_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db_tx),
    auth_service: AuthService = Depends(get_auth_service),
) -> EvalTokenResponse:
    """Create an isolated evaluator user/profile and return a short-lived scope='eval' JWT."""
    result = auth_service.issue_eval_token(db, payload)
    db.commit()
    return result
