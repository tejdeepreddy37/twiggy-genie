"""Real Google Gen AI SDK provider behind the model-agnostic LLMProvider protocol."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.ai.mock_provider import MockLLMProvider
from app.ai.provider import (
    ChatMessage,
    LLMProvider,
    LLMResponse,
    LLMUsage,
    ToolCallProposal,
    ToolDefinition,
)
from app.config import Settings
from app.observability import log_transport_event

_PLACEHOLDER_GEMINI = "replace_with_your_gemini_api_key"
_RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})


class GeminiConfigurationError(RuntimeError):
    """Raised when GeminiProvider is instantiated without valid credentials/model."""


def _extract_retry_after_seconds(exc: genai_errors.APIError) -> float | None:
    """Read numeric Retry-After header seconds from an APIError response when present."""
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None)
    if not headers or not hasattr(headers, "get"):
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw is None:
        return None
    try:
        val = float(str(raw).strip())
        return val if val > 0 else None
    except ValueError:
        return None


def _encode_thought_signature(raw_sig: object) -> str | None:
    """Encode opaque Gemini thought_signature bytes safely for JSON/model storage."""
    if isinstance(raw_sig, (bytes, bytearray)) and len(raw_sig) > 0:
        return base64.b64encode(bytes(raw_sig)).decode("ascii")
    if isinstance(raw_sig, str) and raw_sig:
        return raw_sig
    return None


def _decode_thought_signature(encoded: str | None) -> bytes | None:
    """Decode stored base64 thought_signature back to bytes without inventing data."""
    if not encoded:
        return None
    try:
        return base64.b64decode(encoded.encode("ascii"), validate=True)
    except (binascii.Error, ValueError):
        return None


def _parse_tool_response_dict(content: str) -> dict[str, Any]:
    if not content:
        return {"result": ""}
    try:
        parsed = json.loads(content)
        if isinstance(parsed, dict):
            return parsed
        return {"result": parsed}
    except json.JSONDecodeError:
        return {"result": content}


def _to_genai_contents(messages: list[ChatMessage]) -> list[types.Content]:
    contents: list[types.Content] = []
    idx = 0
    while idx < len(messages):
        msg = messages[idx]
        if msg.role == "system":
            idx += 1
            continue
        if msg.role == "user":
            contents.append(types.Content(role="user", parts=[types.Part(text=msg.content)]))
            idx += 1
        elif msg.role == "assistant":
            parts: list[types.Part] = []
            if msg.content:
                parts.append(types.Part(text=msg.content))
            for tc in msg.tool_calls:
                sig_bytes = _decode_thought_signature(tc.thought_signature)
                if sig_bytes is not None:
                    parts.append(
                        types.Part(
                            function_call=types.FunctionCall(
                                name=tc.name,
                                args=dict(tc.arguments),
                            ),
                            thought_signature=sig_bytes,
                        )
                    )
                else:
                    parts.append(
                        types.Part.from_function_call(
                            name=tc.name,
                            args=dict(tc.arguments),
                        )
                    )
            if not parts:
                parts.append(types.Part(text=""))
            contents.append(types.Content(role="model", parts=parts))
            idx += 1
        elif msg.role == "tool":
            # Gemini API requires all function_response parts for a parallel tool-call turn
            # to be grouped inside one Content(role="user") message.
            tool_parts: list[types.Part] = []
            while idx < len(messages) and messages[idx].role == "tool":
                tool_msg = messages[idx]
                tool_parts.append(
                    types.Part.from_function_response(
                        name=tool_msg.tool_name or "tool_result",
                        response=_parse_tool_response_dict(tool_msg.content),
                    )
                )
                idx += 1
            contents.append(types.Content(role="user", parts=tool_parts))
        else:
            idx += 1
    return contents


def _to_genai_tools(tools: list[ToolDefinition]) -> list[types.Tool] | None:
    if not tools:
        return None
    declarations = [
        types.FunctionDeclaration(
            name=tool.name,
            description=tool.description,
            parameters_json_schema=dict(tool.input_schema),
        )
        for tool in tools
    ]
    return [types.Tool(function_declarations=declarations)]


class GeminiProvider:
    """Google Gen AI SDK implementation of LLMProvider with bounded retries and safe logs."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
        max_output_tokens: int = 2048,
        max_retries: int = 3,
        temperature: float = 0.0,
        client: Any | None = None,
        fallback_provider: LLMProvider | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        cleaned_key = (api_key or "").strip()
        cleaned_model = (model or "").strip()
        if client is None and (not cleaned_key or cleaned_key == _PLACEHOLDER_GEMINI):
            raise GeminiConfigurationError(
                "GeminiProvider requires a non-placeholder GEMINI_API_KEY"
            )
        if not cleaned_model:
            raise GeminiConfigurationError(
                "GeminiProvider requires a configured GEMINI_MODEL"
            )

        self._api_key = cleaned_key
        self._model = cleaned_model
        self._timeout_seconds = max(0.5, float(timeout_seconds))
        self._max_output_tokens = max(64, int(max_output_tokens))
        self._max_retries = max(0, int(max_retries))
        self._temperature = float(temperature)
        self._fallback_provider = fallback_provider
        self._sleep_fn = sleep_fn
        self._injected_client = client

    def _acquire_client(self) -> tuple[Any, bool]:
        """Return (client, owns_client) so live requests bind to the active event loop."""
        if self._injected_client is not None:
            return self._injected_client, False
        client = genai.Client(
            api_key=self._api_key,
            http_options=types.HttpOptions(timeout=int(self._timeout_seconds * 1000)),
        )
        return client, True

    async def _handle_failure(
        self,
        *,
        error_code: str,
        safe_message: str,
        latency_ms: float,
        messages: list[ChatMessage],
        tools: list[ToolDefinition],
        system_prompt: str,
    ) -> LLMResponse:
        log_transport_event(
            transport="gemini",
            status="error",
            latency_ms=latency_ms,
            error_code=error_code,
            extra={"model": self._model},
        )
        if self._fallback_provider is not None:
            fb = await self._fallback_provider.generate(messages, tools, system_prompt)
            notice = (
                f"[Deterministic mock fallback active because Gemini failed: {error_code}] "
                f"{fb.text or ''}"
            ).strip()
            return fb.model_copy(
                update={
                    "provider": "mock-fallback",
                    "text": notice if not fb.tool_calls else fb.text,
                }
            )
        return LLMResponse(
            text=safe_message,
            tool_calls=[],
            finish_reason="error",
            usage=LLMUsage(input_tokens=0, output_tokens=0),
            provider="gemini",
            model=self._model,
        )

    async def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolDefinition],
        system_prompt: str,
    ) -> LLMResponse:
        contents = _to_genai_contents(messages)
        genai_tools = _to_genai_tools(tools)

        config = types.GenerateContentConfig(
            system_instruction=system_prompt or None,
            temperature=self._temperature,
            max_output_tokens=self._max_output_tokens,
            tools=genai_tools,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

        start = time.perf_counter()
        deadline = time.monotonic() + self._timeout_seconds
        raw_response: Any = None
        last_error_code = "GEMINI_ERROR"
        client, owns_client = self._acquire_client()
        early_failure: dict[str, str] | None = None

        try:
            for attempt in range(self._max_retries + 1):
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    last_error_code = "GEMINI_TIMEOUT"
                    break

                retry_delay = 0.05 * (2**attempt)
                try:
                    raw_response = await asyncio.wait_for(
                        client.aio.models.generate_content(
                            model=self._model,
                            contents=contents,
                            config=config,
                        ),
                        timeout=remaining,
                    )
                    break
                except TimeoutError:
                    last_error_code = "GEMINI_TIMEOUT"
                except genai_errors.APIError as exc:
                    code_num = getattr(exc, "code", None)
                    last_error_code = f"GEMINI_API_{code_num or 'ERROR'}"
                    if code_num not in _RETRYABLE_STATUS_CODES:
                        early_failure = {
                            "error_code": last_error_code,
                            "safe_message": "The AI model request was rejected. Please try again cleanly.",
                        }
                        break
                    if code_num == 429:
                        retry_after = _extract_retry_after_seconds(exc)
                        base_delay = 5.0 * (2**attempt)
                        retry_delay = max(base_delay, retry_after) if retry_after is not None else base_delay
                except Exception:
                    early_failure = {
                        "error_code": "GEMINI_UNEXPECTED_ERROR",
                        "safe_message": "The AI model encountered an unexpected failure.",
                    }
                    break

                if attempt < self._max_retries:
                    remaining_after = deadline - time.monotonic()
                    if remaining_after <= 0.05:
                        break
                    jittered = retry_delay * random.uniform(0.75, 1.0)
                    await self._sleep_fn(min(jittered, max(0.0, remaining_after - 0.05)))
        finally:
            if owns_client:
                aio_client = getattr(client, "aio", None)
                aclose = getattr(aio_client, "aclose", None)
                if callable(aclose):
                    try:
                        await aclose()
                    except Exception:
                        pass

        if early_failure is not None:
            return await self._handle_failure(
                error_code=early_failure["error_code"],
                safe_message=early_failure["safe_message"],
                latency_ms=(time.perf_counter() - start) * 1000.0,
                messages=messages,
                tools=tools,
                system_prompt=system_prompt,
            )

        if raw_response is None:
            return await self._handle_failure(
                error_code=last_error_code,
                safe_message="The AI model did not respond within retry limits.",
                latency_ms=(time.perf_counter() - start) * 1000.0,
                messages=messages,
                tools=tools,
                system_prompt=system_prompt,
            )

        latency_ms = (time.perf_counter() - start) * 1000.0
        usage_meta = getattr(raw_response, "usage_metadata", None)
        input_tokens = int(getattr(usage_meta, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage_meta, "candidates_token_count", 0) or 0)

        proposals: list[ToolCallProposal] = []
        raw_call_entries: list[tuple[Any, str | None]] = []
        text_chunks: list[str] = []
        candidates = getattr(raw_response, "candidates", None) or []
        if candidates:
            first_content = getattr(candidates[0], "content", None)
            cand_parts = getattr(first_content, "parts", None) or []
            for part in cand_parts:
                fc = getattr(part, "function_call", None)
                if fc is not None:
                    raw_call_entries.append(
                        (fc, _encode_thought_signature(getattr(part, "thought_signature", None)))
                    )
                else:
                    part_text = getattr(part, "text", None)
                    if isinstance(part_text, str) and not getattr(part, "thought", False):
                        text_chunks.append(part_text)

        if not raw_call_entries:
            for fc in getattr(raw_response, "function_calls", None) or []:
                raw_call_entries.append(
                    (fc, _encode_thought_signature(getattr(fc, "thought_signature", None)))
                )

        for idx, (fc, encoded_sig) in enumerate(raw_call_entries, start=1):
            fc_name = getattr(fc, "name", None)
            fc_args = getattr(fc, "args", None)
            if not isinstance(fc_name, str) or not fc_name or not isinstance(fc_args, dict):
                return await self._handle_failure(
                    error_code="GEMINI_MALFORMED_FUNCTION_CALL",
                    safe_message="The AI model returned a malformed tool call.",
                    latency_ms=latency_ms,
                    messages=messages,
                    tools=tools,
                    system_prompt=system_prompt,
                )
            proposals.append(
                ToolCallProposal(
                    id=f"gemini-call-{idx}",
                    name=fc_name,
                    arguments=dict(fc_args),
                    thought_signature=encoded_sig,
                )
            )

        if candidates:
            text_value: str | None = "".join(text_chunks) if text_chunks else None
        else:
            raw_text = getattr(raw_response, "text", None)
            text_value = raw_text if isinstance(raw_text, str) else None

        finish_reason = "tool_calls" if proposals else "stop"
        if not proposals and not (text_value and text_value.strip()):
            return await self._handle_failure(
                error_code="GEMINI_EMPTY_RESPONSE",
                safe_message="The AI model returned an empty response.",
                latency_ms=latency_ms,
                messages=messages,
                tools=tools,
                system_prompt=system_prompt,
            )

        log_transport_event(
            transport="gemini",
            status="ok",
            latency_ms=latency_ms,
            extra={
                "model": self._model,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "tool_call_count": len(proposals),
            },
        )
        return LLMResponse(
            text=text_value,
            tool_calls=proposals,
            finish_reason=finish_reason,
            usage=LLMUsage(input_tokens=input_tokens, output_tokens=output_tokens),
            provider="gemini",
            model=self._model,
        )


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate the configured LLMProvider from application settings."""
    if settings.ai_provider == "mock":
        return MockLLMProvider()

    fallback: LLMProvider | None = MockLLMProvider() if settings.ai_fallback_to_mock else None
    return GeminiProvider(
        api_key=settings.gemini_api_key or "",
        model=settings.gemini_model or "",
        timeout_seconds=settings.ai_request_timeout_seconds,
        max_output_tokens=settings.ai_max_output_tokens,
        fallback_provider=fallback,
    )
