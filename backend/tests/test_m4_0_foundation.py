"""M4.0 foundation, configuration, observability, and MCP SDK compatibility tests."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.ai import (
    ChatMessage,
    LLMProvider,
    LLMResponse,
    LLMUsage,
    MockLLMProvider,
    ToolCallProposal,
    ToolDefinition,
)
from app.api.deps import get_db_session_factory, get_db_tx
from app.config import Settings, validate_startup_settings
from app.db.enums import VegType
from app.db.models import Base, Dish, Restaurant
from app.db.seed import DEFAULT_DATA_DIR, DatasetValidationError, load_and_validate_dataset
from app.db.session import engine
from app.main import app
from app.observability import redact_sensitive_mapping

ALLOWED_TEST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
REQUIRED_TEST_DATABASE = "twiggy_genie_test"

EXPECTED_MCP_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


@contextmanager
def _isolated_schema_and_app_overrides(
    target_engine: Engine,
) -> Generator[Session, None, None]:
    if target_engine.url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(f"Refusing non-local host: {target_engine.url.host!r}")
    schema_name = f"test_m40_{uuid.uuid4().hex[:12]}"
    with target_engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar() != REQUIRED_TEST_DATABASE:
            raise RuntimeError("Wrong test database")
        schema_created = False
        primary_exc: BaseException | None = None
        try:
            conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
            schema_created = True
            conn.execute(text(f'SET search_path TO "{schema_name}"'))
            conn.commit()
            Base.metadata.create_all(bind=conn)
            conn.commit()

            with Session(bind=conn) as db:
                db.commit()

                def _override_db_tx() -> Generator[Session, None, None]:
                    db.begin()
                    try:
                        yield db
                        if db.in_transaction():
                            db.commit()
                    except BaseException:
                        if db.in_transaction():
                            db.rollback()
                        raise

                def _session_factory() -> Session:
                    worker_conn = engine.connect()
                    worker_conn.execute(text(f'SET search_path TO "{schema_name}"'))
                    worker_conn.commit()
                    sess = sessionmaker(bind=worker_conn)()
                    orig_close = sess.close

                    def _close_with_conn() -> None:
                        try:
                            orig_close()
                        finally:
                            worker_conn.close()

                    sess.close = _close_with_conn  # type: ignore[method-assign]
                    return sess

                previous_overrides = app.dependency_overrides.copy()
                app.dependency_overrides[get_db_tx] = _override_db_tx
                app.dependency_overrides[get_db_session_factory] = lambda: _session_factory
                try:
                    yield db
                finally:
                    app.dependency_overrides.clear()
                    app.dependency_overrides.update(previous_overrides)
        except BaseException as exc:
            primary_exc = exc
            raise
        finally:
            try:
                conn.rollback()
                conn.execute(text("SET search_path TO public"))
                if schema_created:
                    conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
                conn.commit()
            except Exception:
                if primary_exc is None:
                    raise


def _base_test_settings(**overrides: object) -> Settings:
    payload: dict[str, object] = {
        "database_url": "postgresql+psycopg://postgres@localhost:5432/twiggy_genie_test",
        "jwt_secret_key": "unit-test-jwt-secret-key-at-least-32-chars",
        "environment": "test",
        "ai_provider": "mock",
        "gemini_api_key": "",
        "gemini_model": "",
    }
    payload.update(overrides)
    return Settings(**payload)


def test_ai_startup_settings_mock_mode_without_gemini_credentials() -> None:
    """Mock provider mode succeeds with zero Gemini API credentials."""
    settings = _base_test_settings(ai_provider="mock", gemini_api_key="", gemini_model="")
    validate_startup_settings(settings)


def test_ai_startup_settings_production_gemini_requires_real_key_and_model() -> None:
    """Production Gemini mode fails closed if API key or model is missing/placeholder."""
    missing_key = _base_test_settings(
        environment="production",
        ai_provider="gemini",
        gemini_api_key="",
        gemini_model="gemini-2.5-flash",
    )
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        validate_startup_settings(missing_key)

    placeholder_key = _base_test_settings(
        environment="production",
        ai_provider="gemini",
        gemini_api_key="replace_with_your_gemini_api_key",
        gemini_model="gemini-2.5-flash",
    )
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        validate_startup_settings(placeholder_key)

    missing_model = _base_test_settings(
        environment="production",
        ai_provider="gemini",
        gemini_api_key="real-non-placeholder-gemini-key",
        gemini_model="",
    )
    with pytest.raises(RuntimeError, match="GEMINI_MODEL"):
        validate_startup_settings(missing_model)

    valid_prod = _base_test_settings(
        environment="production",
        ai_provider="gemini",
        gemini_api_key="real-non-placeholder-gemini-key",
        gemini_model="gemini-2.5-flash",
    )
    validate_startup_settings(valid_prod)


def test_cloud_postgresql_url_normalization_and_pooler_detection() -> None:
    """Neon/Render postgres:// URLs normalize to psycopg 3 and pooler hosts are detected."""
    from app.db.session import _uses_connection_pooler, normalize_postgresql_url

    assert (
        normalize_postgresql_url("postgres://u:p@ep-abc.us-east-2.aws.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://u:p@ep-abc.us-east-2.aws.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_postgresql_url("postgresql://u:p@host/db?sslmode=require")
        == "postgresql+psycopg://u:p@host/db?sslmode=require"
    )
    assert _uses_connection_pooler("postgresql+psycopg://u:p@ep-abc-pooler.us-east-2.aws.neon.tech/neondb")
    assert not _uses_connection_pooler("postgresql+psycopg://u:p@ep-abc.us-east-2.aws.neon.tech/neondb")


def test_ai_startup_settings_rejects_invalid_provider_and_bounds() -> None:
    """Unsupported provider names, invalid token/timeout bounds, and weak prod secrets fail."""
    with pytest.raises(ValidationError):
        _base_test_settings(ai_provider="openai")
    with pytest.raises(ValidationError):
        _base_test_settings(ai_request_timeout_seconds=0)
    with pytest.raises(ValidationError):
        _base_test_settings(ai_max_input_tokens=0)
    with pytest.raises(ValidationError):
        _base_test_settings(ai_max_output_tokens=0)

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_startup_settings(
            _base_test_settings(environment="production", jwt_secret_key="too-short")
        )
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        validate_startup_settings(
            _base_test_settings(environment="production", cors_origins=["*"])
        )


def test_mock_llm_provider_protocol_and_deterministic_outputs() -> None:
    """MockLLMProvider satisfies LLMProvider Protocol cleanly without network calls."""
    scripted = LLMResponse(
        text="Adding paneer tikka.",
        tool_calls=[
            ToolCallProposal(id="tc-1", name="add_to_cart", arguments={"dish_id": "D001", "quantity": 1})
        ],
        finish_reason="tool_calls",
        usage=LLMUsage(input_tokens=10, output_tokens=5),
        provider="mock",
        model="mock-genie-v1",
    )
    provider = MockLLMProvider(scripted_responses=[scripted])
    assert isinstance(provider, LLMProvider)

    tools = [
        ToolDefinition(
            name="search_restaurants",
            description="Search restaurants",
            input_schema={"type": "object", "properties": {"query": {"type": "string"}}},
        )
    ]

    async def _run() -> tuple[LLMResponse, LLMResponse, LLMResponse]:
        first = await provider.generate(
            [ChatMessage(role="user", content="add paneer")],
            tools,
            "system",
        )
        second = await provider.generate(
            [ChatMessage(role="user", content="Please search South Indian")],
            tools,
            "system",
        )
        third = await provider.generate(
            [ChatMessage(role="user", content="Hello Genie")],
            tools,
            "system",
        )
        return first, second, third

    first, second, third = anyio.run(_run, backend="asyncio")
    assert first == scripted
    assert second.finish_reason == "tool_calls"
    assert second.tool_calls[0].name == "search_restaurants"
    assert third.finish_reason == "stop"
    assert "Mock Genie ready" in (third.text or "")
    assert len(provider.calls) == 3


def test_request_tracing_header_and_secret_redaction(caplog: pytest.LogCaptureFixture) -> None:
    """X-Request-ID propagates safely and structured logs never emit secrets."""
    secret_bearer = "super-secret-jwt-token-do-not-log"
    secret_password = "MySecretPassword123!"
    redacted = redact_sensitive_mapping(
        {
            "authorization": f"Bearer {secret_bearer}",
            "confirmation_token": "tok_secret_123",
            "message": "User private message body",
            "nested": {"password": secret_password, "gemini_api_key": "AIzaSecretKey"},
            "tool_name": "search_restaurants",
        }
    )
    assert redacted["authorization"] == "[REDACTED]"
    assert redacted["confirmation_token"] == "[REDACTED]"
    assert redacted["message"] == "[REDACTED]"
    assert redacted["nested"]["password"] == "[REDACTED]"
    assert redacted["nested"]["gemini_api_key"] == "[REDACTED]"
    assert redacted["tool_name"] == "search_restaurants"

    with caplog.at_level(logging.INFO, logger="twiggy_genie.observability"):
        with TestClient(app) as client:
            resp = client.get(
                "/profile",
                headers={
                    "X-Request-ID": "trace-req-42",
                    "Authorization": f"Bearer {secret_bearer}",
                },
            )
            assert resp.status_code == 401
            assert resp.headers.get("X-Request-ID") == "trace-req-42"

            unsafe = client.get(
                "/profile",
                headers={"X-Request-ID": "bad\nlog-injection-attempt"},
            )
            assert unsafe.status_code == 401
            generated_id = unsafe.headers.get("X-Request-ID")
            assert generated_id is not None
            assert "\n" not in generated_id
            assert generated_id != "bad\nlog-injection-attempt"

    combined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "trace-req-42" in combined_logs
    assert '"transport": "http"' in combined_logs
    assert secret_bearer not in combined_logs
    assert secret_password not in combined_logs


def test_missing_dataset_directory_fails_with_clear_error(tmp_path: Path) -> None:
    """Missing competition dataset directory fails explicitly before any DB write."""
    missing = tmp_path / "does_not_exist"
    with pytest.raises(DatasetValidationError, match="Dataset directory not found"):
        load_and_validate_dataset(missing)
    assert (DEFAULT_DATA_DIR / "restaurants.json").is_file()
    assert (DEFAULT_DATA_DIR / "dishes.json").is_file()


def test_official_mcp_sdk_streamable_http_compatibility(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Official mcp ClientSession completes initialize, tools/list, and tools/call over /mcp."""
    with _isolated_schema_and_app_overrides(engine) as db:
        db.begin()
        r1 = Restaurant(
            id="R001",
            name="Green Leaf",
            city="Bengaluru",
            cuisine="South Indian",
            description="Authentic veg kitchen.",
            lat=12.9716,
            lng=77.5946,
            rating=4.5,
            open_hours="08:00-23:00",
            is_open=True,
            price_band=2,
        )
        d1 = Dish(
            id="D001",
            restaurant_id="R001",
            name="Masala Dosa",
            veg_type=VegType.VEG,
            jain_friendly=False,
            spice_level=2,
            allergens=[],
            price_paise=15000,
            prep_minutes=15,
            rating=4.6,
        )
        db.add_all([r1, d1])
        db.commit()

        with TestClient(app) as client:
            reg_resp = client.post(
                "/auth/register",
                json={
                    "email": "mcp-sdk@example.com",
                    "password": "StrongPassword123!",
                },
            )
            assert reg_resp.status_code == 201
            token = reg_resp.json()["access_token"]
            prof_resp = client.patch(
                "/profile",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "city": "Bengaluru",
                    "diet": "veg",
                    "allergens": [],
                    "default_budget_paise": 100000,
                },
            )
            assert prof_resp.status_code == 200

        async def _exercise_mcp_sdk() -> tuple[str, set[str], dict[str, list[str]], dict]:
            headers = {
                "Authorization": f"Bearer {token}",
                "X-Request-ID": "mcp-sdk-check-1",
            }
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
                headers=headers,
            ) as http_client:
                async with streamable_http_client(
                    "http://testserver/mcp",
                    http_client=http_client,
                    terminate_on_close=False,
                ) as (read_stream, write_stream, _get_session_id):
                    async with ClientSession(read_stream, write_stream) as mcp_session:
                        init_res = await mcp_session.initialize()
                        tools_res = await mcp_session.list_tools()
                        tool_names = {tool.name for tool in tools_res.tools}
                        tool_props = {
                            tool.name: list(
                                (tool.inputSchema or {}).get("properties", {}).keys()
                            )
                            for tool in tools_res.tools
                        }
                        call_res = await mcp_session.call_tool(
                            "search_restaurants",
                            {"city": "Bengaluru", "cuisine": "South Indian"},
                        )
                        assert not call_res.isError
                        assert call_res.content
                        payload = json.loads(call_res.content[0].text)
                        return init_res.serverInfo.name, tool_names, tool_props, payload

        with caplog.at_level(logging.INFO, logger="twiggy_genie.observability"):
            server_name, tool_names, tool_props, payload = anyio.run(
                _exercise_mcp_sdk,
                backend="asyncio",
            )

        assert server_name == "twiggy-genie-mcp"
        assert tool_names == EXPECTED_MCP_TOOLS
        for props in tool_props.values():
            assert "user_id" not in props
        assert payload["total"] == 1
        assert payload["restaurants"][0]["id"] == "R001"

        mcp_logs = [
            rec.getMessage()
            for rec in caplog.records
            if '"transport": "mcp"' in rec.getMessage()
        ]
        assert any(
            '"tool_name": "search_restaurants"' in line
            and '"request_id": "mcp-sdk-check-1"' in line
            and '"status": "ok"' in line
            for line in mcp_logs
        )
        assert token not in "\n".join(rec.getMessage() for rec in caplog.records)
