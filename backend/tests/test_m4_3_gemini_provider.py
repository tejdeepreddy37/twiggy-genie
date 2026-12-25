"""M4.3 contract and mocked-SDK tests for GeminiProvider."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

import anyio
import pytest
from google.genai import errors as genai_errors
from google.genai import types

from app.ai import (
    ChatMessage,
    GeminiConfigurationError,
    GeminiProvider,
    LLMProvider,
    MockLLMProvider,
    ToolCallProposal,
    build_llm_provider,
    get_mcp_tool_definitions,
)
from app.ai.gemini import _to_genai_contents, _to_genai_tools
from app.config import Settings


class _FakeAsyncModels:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    async def generate_content(
        self,
        *,
        model: str,
        contents: Any,
        config: Any,
    ) -> Any:
        self.calls.append({"model": model, "contents": contents, "config": config})
        res = self._handler(model=model, contents=contents, config=config)
        if asyncio.iscoroutine(res):
            return await res
        return res


class _FakeGenAIClient:
    def __init__(self, handler: Any) -> None:
        self.models_impl = _FakeAsyncModels(handler)
        self.aio = SimpleNamespace(models=self.models_impl)


def _settings(**overrides: object) -> Settings:
    payload: dict[str, object] = {
        "database_url": "postgresql+psycopg://postgres@localhost:5432/twiggy_genie_test",
        "jwt_secret_key": "unit-test-jwt-secret-key-at-least-32-chars",
        "environment": "test",
        "ai_provider": "gemini",
        "gemini_api_key": "test-non-placeholder-gemini-key",
        "gemini_model": "gemini-2.5-flash",
    }
    payload.update(overrides)
    return Settings(**payload)


def test_gemini_provider_configuration_and_protocol() -> None:
    """Factory validates credentials/model and returns protocol-compliant GeminiProvider."""
    with pytest.raises(GeminiConfigurationError, match="GEMINI_API_KEY"):
        build_llm_provider(_settings(gemini_api_key="replace_with_your_gemini_api_key"))

    with pytest.raises(GeminiConfigurationError, match="GEMINI_MODEL"):
        build_llm_provider(_settings(gemini_model=""))

    provider = build_llm_provider(_settings())
    assert isinstance(provider, GeminiProvider)
    assert isinstance(provider, LLMProvider)

    mock_provider = build_llm_provider(_settings(ai_provider="mock", gemini_api_key="", gemini_model=""))
    assert isinstance(mock_provider, MockLLMProvider)


def test_all_eight_mcp_tools_translate_to_google_genai_declarations() -> None:
    """All 8 MCP tool schemas serialize into valid google.genai FunctionDeclaration tools."""
    mcp_tools = get_mcp_tool_definitions()
    genai_tools = _to_genai_tools(mcp_tools)
    assert genai_tools is not None
    assert len(genai_tools) == 1
    decls = genai_tools[0].function_declarations
    assert decls is not None
    assert len(decls) == 8
    assert {d.name for d in decls} == {t.name for t in mcp_tools}

    contents = _to_genai_contents(
        [
            ChatMessage(role="user", content="Search dosa in Bengaluru"),
            ChatMessage(
                role="assistant",
                content="",
                tool_calls=[
                    ToolCallProposal(
                        id="c1",
                        name="search_restaurants",
                        arguments={"city": "Bengaluru"},
                    )
                ],
            ),
            ChatMessage(
                role="tool",
                tool_call_id="c1",
                tool_name="search_restaurants",
                content='{"restaurants": [{"id": "R001"}], "total": 1}',
            ),
        ]
    )
    assert len(contents) == 3
    assert isinstance(contents[0], types.Content)
    assert contents[1].role == "model"
    assert contents[2].role == "user"

    # Parallel consecutive tool responses MUST be grouped into one user Content turn
    parallel_contents = _to_genai_contents(
        [
            ChatMessage(role="user", content="Find dosas and show menu"),
            ChatMessage(
                role="assistant",
                content="",
                tool_calls=[
                    ToolCallProposal(id="c1", name="search_restaurants", arguments={"city": "Bengaluru"}),
                    ToolCallProposal(id="c2", name="get_menu", arguments={"restaurant_id": "R001"}),
                ],
            ),
            ChatMessage(role="tool", tool_call_id="c1", tool_name="search_restaurants", content='{"total": 1}'),
            ChatMessage(role="tool", tool_call_id="c2", tool_name="get_menu", content='{"dishes": []}'),
        ]
    )
    assert len(parallel_contents) == 3
    assert parallel_contents[2].role == "user"
    assert len(parallel_contents[2].parts or []) == 2


def test_gemini_multi_tool_calls_usage_and_log_safety(caplog: pytest.LogCaptureFixture) -> None:
    """Mocked SDK multi-tool call populates proposals, token counts, and secret-free logs."""
    secret_key = "dummy-test-gemini-key-not-real-999"
    private_prompt = "Deliver to 221B Secret Residence for user alice@example.com"

    fake_response = SimpleNamespace(
        text=None,
        function_calls=[
            SimpleNamespace(
                name="search_restaurants",
                args={"city": "Bengaluru", "cuisine": "South Indian"},
            ),
            SimpleNamespace(
                name="get_menu",
                args={"restaurant_id": "R001"},
            ),
        ],
        usage_metadata=SimpleNamespace(prompt_token_count=111, candidates_token_count=29),
    )
    fake_client = _FakeGenAIClient(lambda **_kw: fake_response)
    provider = GeminiProvider(
        api_key=secret_key,
        model="gemini-2.5-flash",
        client=fake_client,
    )

    with caplog.at_level(logging.INFO, logger="twiggy_genie.observability"):
        res = anyio.run(
            provider.generate,
            [ChatMessage(role="user", content=private_prompt)],
            get_mcp_tool_definitions(),
            "Secret system instruction prompt",
            backend="asyncio",
        )

    assert res.provider == "gemini"
    assert res.model == "gemini-2.5-flash"
    assert res.finish_reason == "tool_calls"
    assert [(tc.name, tc.arguments) for tc in res.tool_calls] == [
        ("search_restaurants", {"city": "Bengaluru", "cuisine": "South Indian"}),
        ("get_menu", {"restaurant_id": "R001"}),
    ]
    assert res.usage.input_tokens == 111
    assert res.usage.output_tokens == 29

    # Verify automatic function calling was explicitly disabled so orchestrator owns execution
    cfg = fake_client.models_impl.calls[0]["config"]
    assert cfg.automatic_function_calling.disable is True

    combined_logs = "\n".join(r.getMessage() for r in caplog.records)
    assert '"transport": "gemini"' in combined_logs
    assert '"input_tokens": 111' in combined_logs
    assert secret_key not in combined_logs
    assert private_prompt not in combined_logs
    assert "Secret system instruction" not in combined_logs


def test_gemini_retries_malformed_outputs_and_explicit_fallback() -> None:
    """Transient 503 retries recover; malformed/exhausted errors never fake Gemini success."""
    attempts = {"count": 0}

    async def _no_sleep(_sec: float) -> None:
        return None

    def _flaky_handler(**_kw: Any) -> Any:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise genai_errors.APIError(503, {"error": {"message": "temporary unavailable"}})
        return SimpleNamespace(
            text="Recovered Gemini answer",
            function_calls=[],
            usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5),
        )

    flaky_provider = GeminiProvider(
        api_key="test-key",
        model="gemini-2.5-flash",
        client=_FakeGenAIClient(_flaky_handler),
        max_retries=2,
        sleep_fn=_no_sleep,
    )
    recovered = anyio.run(
        flaky_provider.generate,
        [ChatMessage(role="user", content="Hello")],
        [],
        "sys",
        backend="asyncio",
    )
    assert attempts["count"] == 2
    assert recovered.finish_reason == "stop"
    assert recovered.text == "Recovered Gemini answer"

    # Malformed function call args fails honestly without fallback
    malformed_client = _FakeGenAIClient(
        lambda **_kw: SimpleNamespace(
            text=None,
            function_calls=[SimpleNamespace(name="search_restaurants", args="not-a-dict")],
            usage_metadata=None,
        )
    )
    malformed_provider = GeminiProvider(
        api_key="test-key",
        model="gemini-2.5-flash",
        client=malformed_client,
        max_retries=0,
        sleep_fn=_no_sleep,
    )
    bad = anyio.run(
        malformed_provider.generate,
        [ChatMessage(role="user", content="Hello")],
        [],
        "sys",
        backend="asyncio",
    )
    assert bad.finish_reason == "error"
    assert bad.provider == "gemini"
    assert bad.tool_calls == []

    # Non-retryable 400 error with explicit fallback_provider marks provider="mock-fallback"
    non_retry_calls = {"count": 0}

    def _bad_req_handler(**_kw: Any) -> Any:
        non_retry_calls["count"] += 1
        raise genai_errors.APIError(400, {"error": {"message": "bad request"}})

    fallback_provider = GeminiProvider(
        api_key="test-key",
        model="gemini-2.5-flash",
        client=_FakeGenAIClient(_bad_req_handler),
        max_retries=2,
        fallback_provider=MockLLMProvider(),
        sleep_fn=_no_sleep,
    )
    fb_res = anyio.run(
        fallback_provider.generate,
        [ChatMessage(role="user", content="Hello")],
        [],
        "sys",
        backend="asyncio",
    )
    assert non_retry_calls["count"] == 1
    assert fb_res.provider == "mock-fallback"
    assert "mock fallback active" in (fb_res.text or "").lower()


def test_gemini_timeout_never_hangs_or_pretends_success() -> None:
    """Timeout in Gemini SDK returns clean error response."""

    async def _hang(**_kw: Any) -> Any:
        await asyncio.sleep(2.0)
        return SimpleNamespace(text="never reached", function_calls=[], usage_metadata=None)

    async def _no_sleep(_sec: float) -> None:
        return None

    timeout_provider = GeminiProvider(
        api_key="test-key",
        model="gemini-2.5-flash",
        client=_FakeGenAIClient(_hang),
        timeout_seconds=0.5,
        max_retries=0,
        sleep_fn=_no_sleep,
    )
    res = anyio.run(
        timeout_provider.generate,
        [ChatMessage(role="user", content="Timeout test")],
        [],
        "sys",
        backend="asyncio",
    )
    assert res.finish_reason == "error"
    assert res.provider == "gemini"


def test_gemini_thought_signature_round_trip_and_parallel_responses() -> None:
    """thought_signature bytes are preserved across generate() -> _to_genai_contents(), never invented."""
    raw_sig = b"\x01\x02opaque-thought-sig"
    fake_candidate = types.Candidate(
        content=types.Content(
            role="model",
            parts=[
                types.Part(
                    function_call=types.FunctionCall(
                        name="search_restaurants",
                        args={"city": "Bengaluru"},
                    ),
                    thought_signature=raw_sig,
                ),
                types.Part.from_function_call(
                    name="view_cart",
                    args={},
                ),
            ],
        )
    )
    fake_response = SimpleNamespace(
        text=None,
        candidates=[fake_candidate],
        function_calls=[],
        usage_metadata=SimpleNamespace(prompt_token_count=42, candidates_token_count=12),
    )
    provider = GeminiProvider(
        api_key="test-key",
        model="gemini-2.5-flash",
        client=_FakeGenAIClient(lambda **_kw: fake_response),
    )

    first = anyio.run(
        provider.generate,
        [ChatMessage(role="user", content="Check restaurants and cart")],
        get_mcp_tool_definitions(),
        "sys",
        backend="asyncio",
    )
    assert first.finish_reason == "tool_calls"
    assert len(first.tool_calls) == 2
    assert first.tool_calls[0].thought_signature is not None
    assert first.tool_calls[1].thought_signature is None

    rebuilt = _to_genai_contents(
        [
            ChatMessage(role="user", content="Check restaurants and cart"),
            ChatMessage(role="assistant", content="", tool_calls=first.tool_calls),
            ChatMessage(role="tool", tool_call_id=first.tool_calls[0].id, tool_name="search_restaurants", content='{"total": 2}'),
            ChatMessage(role="tool", tool_call_id=first.tool_calls[1].id, tool_name="view_cart", content='{"total_paise": 0}'),
        ]
    )
    assert len(rebuilt) == 3
    model_parts = rebuilt[1].parts or []
    assert model_parts[0].thought_signature == raw_sig
    assert model_parts[1].thought_signature is None
    assert rebuilt[2].role == "user"
    assert len(rebuilt[2].parts or []) == 2


def test_gemini_provider_closes_owned_async_client_across_event_loops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each generate() call creates and closes an owned AsyncClient cleanly across separate loops."""
    lifecycle_events: list[str] = []

    class _OwnedFakeAsyncClient:
        def __init__(self) -> None:
            self.models = _FakeAsyncModels(
                lambda **_kw: SimpleNamespace(
                    text="Loop-safe answer",
                    function_calls=[],
                    usage_metadata=SimpleNamespace(prompt_token_count=5, candidates_token_count=3),
                )
            )

        async def aclose(self) -> None:
            lifecycle_events.append("aclose")

    class _OwnedFakeClient:
        def __init__(self, **_kw: Any) -> None:
            lifecycle_events.append("init")
            self.aio = _OwnedFakeAsyncClient()

    monkeypatch.setattr("app.ai.gemini.genai.Client", _OwnedFakeClient)
    provider = GeminiProvider(api_key="test-key", model="gemini-2.5-flash")

    r1 = anyio.run(provider.generate, [ChatMessage(role="user", content="turn 1")], [], "sys", backend="asyncio")
    r2 = anyio.run(provider.generate, [ChatMessage(role="user", content="turn 2")], [], "sys", backend="asyncio")
    assert r1.text == "Loop-safe answer"
    assert r2.text == "Loop-safe answer"
    assert lifecycle_events == ["init", "aclose", "init", "aclose"]


def test_gemini_429_retry_after_and_deadline_enforcement() -> None:
    """TG-04: 429 retries recover, respect Retry-After + jitter, and enforce end-to-end deadline."""
    sleep_calls: list[float] = []

    async def _record_sleep(sec: float) -> None:
        sleep_calls.append(sec)

    # 1. One 429 with Retry-After followed by success
    attempts_1 = {"n": 0}

    def _429_then_ok(**_kw: Any) -> Any:
        attempts_1["n"] += 1
        if attempts_1["n"] == 1:
            exc = genai_errors.APIError(429, {"error": {"message": "rate limited"}})
            exc.response = SimpleNamespace(headers={"Retry-After": "8"})
            raise exc
        return SimpleNamespace(
            text="Recovered after 429",
            function_calls=[],
            usage_metadata=SimpleNamespace(prompt_token_count=9, candidates_token_count=4),
        )

    p1 = GeminiProvider(
        api_key="test-key",
        model="gemini-2.5-flash",
        client=_FakeGenAIClient(_429_then_ok),
        timeout_seconds=30.0,
        max_retries=2,
        sleep_fn=_record_sleep,
    )
    r1 = anyio.run(p1.generate, [ChatMessage(role="user", content="Hi")], [], "sys", backend="asyncio")
    assert r1.finish_reason == "stop"
    assert r1.text == "Recovered after 429"
    assert len(sleep_calls) == 1
    assert 6.0 <= sleep_calls[0] <= 8.0

    # 2. Multiple 429s exhausting retries return honest error and respect deadline
    sleep_calls.clear()

    def _always_429(**_kw: Any) -> Any:
        raise genai_errors.APIError(429, {"error": {"message": "rate limited"}})

    p2 = GeminiProvider(
        api_key="test-key",
        model="gemini-2.5-flash",
        client=_FakeGenAIClient(_always_429),
        timeout_seconds=1.5,
        max_retries=3,
        sleep_fn=_record_sleep,
    )
    r2 = anyio.run(p2.generate, [ChatMessage(role="user", content="Hi")], [], "sys", backend="asyncio")
    assert r2.finish_reason == "error"
    assert all(s < 1.5 for s in sleep_calls)
