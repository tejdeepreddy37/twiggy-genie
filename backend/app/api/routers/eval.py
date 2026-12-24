"""Competition evaluation token endpoint with gating and per-process rate limiting."""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_auth_service, get_db_tx
from app.config import get_settings
from app.schemas.eval import EvalTokenRequest, EvalTokenResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/eval", tags=["eval"])


class _PerProcessSlidingWindowLimiter:
    """Thread-safe in-memory per-process sliding-window rate limiter.

    Note: Protects single-worker local/competition deployments. Multi-worker or
    distributed production deployments require a shared store (e.g., Redis) or
    an external API gateway rate limiter.
    """

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, *, limit: int, now: float | None = None) -> bool:
        current = now if now is not None else time.monotonic()
        cutoff = current - self._window_seconds
        with self._lock:
            stale_keys = [
                ip
                for ip, timestamps in self._hits.items()
                if not timestamps or timestamps[-1] <= cutoff
            ]
            for stale_ip in stale_keys:
                del self._hits[stale_ip]

            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket
            else:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()

            if len(bucket) >= limit:
                if not bucket:
                    self._hits.pop(key, None)
                return False
            bucket.append(current)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_eval_rate_limiter = _PerProcessSlidingWindowLimiter(window_seconds=60.0)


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
