"""Regression tests for L-3 (rate limiting) and C-4 (eval dead-provider integrity)."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.ai.provider import ChatMessage, LLMProvider, LLMResponse, ToolDefinition
from app.db.models import Base
from app.db.session import engine
from app.main import app
from app.rate_limit import PerProcessSlidingWindowLimiter


def test_l3_sliding_window_limiter_boundary_and_expiry() -> None:
    limiter = PerProcessSlidingWindowLimiter(window_seconds=60.0)
    # Boundary: exactly `limit` requests succeed, (limit + 1) fails
    for idx in range(3):
        assert limiter.allow("10.0.0.1", limit=3, now=100.0 + idx) is True
    assert limiter.allow("10.0.0.1", limit=3, now=103.0) is False

    # Independent key is unaffected
    assert limiter.allow("10.0.0.2", limit=3, now=103.0) is True

    # Expiry: after 60s window passes, key is allowed again
    assert limiter.allow("10.0.0.1", limit=3, now=161.0) is True


def test_l3_login_and_chat_rate_limits_return_429(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.routers import auth as auth_router
    from app.api.routers import chat as chat_router
    from app.config import get_settings

    auth_router._login_rate_limiter.reset()
    chat_router._chat_rate_limiter.reset()

    settings = get_settings()
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 2)
    monkeypatch.setattr(settings, "chat_rate_limit_per_minute", 2)

    # Test login limiter directly via dependency
    class _Req:
        class _Client:
            host = "127.0.0.99"

        client = _Client()

    auth_router._require_login_rate_limit(_Req())  # type: ignore[arg-type]
    auth_router._require_login_rate_limit(_Req())  # type: ignore[arg-type]
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc_info:
        auth_router._require_login_rate_limit(_Req())  # type: ignore[arg-type]
    assert exc_info.value.status_code == 429

    # Test chat limiter per user
    from app.schemas.auth import AuthenticatedUser
    from datetime import datetime, timedelta, timezone

    u = AuthenticatedUser(
        user_id=uuid.uuid4(),
        scope="user",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
    )
    assert chat_router._require_chat_rate_limit(u) == u
    assert chat_router._require_chat_rate_limit(u) == u
    with pytest.raises(HTTPException) as chat_exc:
        chat_router._require_chat_rate_limit(u)
    assert chat_exc.value.status_code == 429

    auth_router._login_rate_limiter.reset()
    chat_router._chat_rate_limiter.reset()


def test_c4_eval_harness_fails_on_dead_provider(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """Dead/error AI provider must produce INFRA_ERROR and 0 passed intents, never PASS."""
    from app.config import get_settings
    from evals import run_eval

    monkeypatch.setattr(get_settings(), "enable_eval_endpoints", True)

    class _DeadProvider(LLMProvider):
        def __init__(self, **_kwargs) -> None:
            pass

        async def generate(
            self,
            messages: list[ChatMessage],
            tools: list[ToolDefinition],
            system_prompt: str,
        ) -> LLMResponse:
            return LLMResponse(
                text="401 Unauthorized: invalid Gemini API key",
                finish_reason="error",
            )

    monkeypatch.setattr(run_eval, "MockEvalPlannerProvider", _DeadProvider)

    report = run_eval.run_evaluation(
        provider_mode="mock",
        limit=3,
        output_path=tmp_path / "dead_eval.json",
    )
    summary = report["summary"]
    assert summary["intents_evaluated"] == 3
    assert summary["passed"] == 0
    assert summary["failed"] == 3
    assert all(r["passed"] is False for r in report["official_intents"])
    assert all(any("INFRA_ERROR" in n for n in r["notes"]) for r in report["official_intents"])
