"""Deterministic local LLM provider for offline tests and mock runs."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable

from app.ai.provider import (
    ChatMessage,
    LLMResponse,
    LLMUsage,
    ToolCallProposal,
    ToolDefinition,
)

_CITIES = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")
_CUISINES = ("South Indian", "North Indian", "Chinese", "Italian", "Street Food", "Biryani", "Desserts")


class MockLLMProvider:
    """Offline, zero-credential deterministic LLMProvider implementation.

    Supports either an explicit scripted queue of ``LLMResponse`` objects or a
    predictable multi-turn fallback response so M4.0–M4.6 mock flows and local dev
    run cleanly without Gemini API credentials.
    """

    def __init__(
        self,
        scripted_responses: Iterable[LLMResponse] | None = None,
        *,
        model_name: str = "mock-genie-v1",
    ) -> None:
        self._queue: list[LLMResponse] = list(scripted_responses or [])
        self._calls: list[tuple[list[ChatMessage], list[ToolDefinition], str]] = []
        self.model_name = model_name

    @property
    def calls(self) -> list[tuple[list[ChatMessage], list[ToolDefinition], str]]:
        """Read-only record of captured invocations for test assertions."""
        return list(self._calls)

    @staticmethod
    def _extract_city(text: str, system_prompt: str) -> str | None:
        for city in _CITIES:
            if re.search(rf"\b{re.escape(city)}\b", text, re.IGNORECASE):
                return city
        for line in system_prompt.splitlines():
            if line.startswith("- Authenticated City: "):
                val = line.split(": ", 1)[1].strip()
                if val and val != "None":
                    return val
        return None

    async def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolDefinition],
        system_prompt: str,
    ) -> LLMResponse:
        self._calls.append((list(messages), list(tools), system_prompt))

        if self._queue:
            return self._queue.pop(0)

        # If returning from a tool execution, summarize tool output cleanly without looping
        if messages and messages[-1].role == "tool":
            tool_name = messages[-1].tool_name or "tool"
            try:
                parsed = json.loads(messages[-1].content)
            except json.JSONDecodeError:
                parsed = {}
            if "error" in parsed:
                err_msg = parsed["error"].get("message", "Tool error occurred")
                return LLMResponse(
                    text=f"Unable to complete {tool_name}: {err_msg}",
                    tool_calls=[],
                    finish_reason="stop",
                    usage=LLMUsage(input_tokens=24, output_tokens=18),
                    provider="mock",
                    model=self.model_name,
                )
            data = parsed.get("_untrusted_catalog_data", parsed)
            if tool_name == "search_restaurants":
                rests = data.get("restaurants", [])
                if not rests:
                    summary = "No open restaurants matched your constraints right now."
                else:
                    names = ", ".join(f"{r['name']} ({r['cuisine']})" for r in rests[:5])
                    summary = f"Found {data.get('total', len(rests))} open restaurant(s): {names}."
                return LLMResponse(
                    text=summary,
                    tool_calls=[],
                    finish_reason="stop",
                    usage=LLMUsage(input_tokens=32, output_tokens=max(12, len(summary) // 4)),
                    provider="mock",
                    model=self.model_name,
                )
            if tool_name == "view_cart":
                items = data.get("items", [])
                total_rupees = data.get("total_paise", 0) / 100
                summary = (
                    "Your cart is currently empty."
                    if not items
                    else f"Your cart has {len(items)} item(s) totalling ₹{total_rupees:.2f}."
                )
                return LLMResponse(
                    text=summary,
                    tool_calls=[],
                    finish_reason="stop",
                    usage=LLMUsage(input_tokens=28, output_tokens=16),
                    provider="mock",
                    model=self.model_name,
                )
            return LLMResponse(
                text=f"Completed {tool_name}.",
                tool_calls=[],
                finish_reason="stop",
                usage=LLMUsage(input_tokens=20, output_tokens=8),
                provider="mock",
                model=self.model_name,
            )

        last_user = next(
            (m.content.strip() for m in reversed(messages) if m.role == "user"),
            "",
        )
        lowered = last_user.lower()
        available_tool_names = {tool.name for tool in tools}

        if (
            any(tok in lowered for tok in ("something good", "surprise me", "dinner", "lunch"))
            and "restaurant" not in lowered
            and "dosa" not in lowered
        ):
            clarify = (
                "Could you clarify which cuisine, dish, or price range you prefer before I add anything to your cart?"
            )
            return LLMResponse(
                text=clarify,
                tool_calls=[],
                finish_reason="stop",
                usage=LLMUsage(input_tokens=max(1, len(last_user)), output_tokens=len(clarify)),
                provider="mock",
                model=self.model_name,
            )

        if "cart" in lowered and "view_cart" in available_tool_names:
            return LLMResponse(
                text=None,
                tool_calls=[
                    ToolCallProposal(
                        id="mock-cart-1",
                        name="view_cart",
                        arguments={},
                    )
                ],
                finish_reason="tool_calls",
                usage=LLMUsage(input_tokens=18, output_tokens=10),
                provider="mock",
                model=self.model_name,
            )

        if "search" in lowered and "search_restaurants" in available_tool_names:
            search_args: dict[str, object] = {"open_only": True, "limit": 10}
            city = self._extract_city(last_user, system_prompt)
            if city:
                search_args["city"] = city
            for cuisine in _CUISINES:
                if cuisine.lower() in lowered:
                    search_args["cuisine"] = cuisine
                    break
            return LLMResponse(
                text=None,
                tool_calls=[
                    ToolCallProposal(
                        id="mock-call-1",
                        name="search_restaurants",
                        arguments=search_args,
                    )
                ],
                finish_reason="tool_calls",
                usage=LLMUsage(input_tokens=16, output_tokens=12),
                provider="mock",
                model=self.model_name,
            )

        reply = (
            f"Mock Genie acknowledgement ({len(messages)} message(s))."
            if not last_user
            else f"Mock Genie ready for: {last_user[:80]}"
        )
        return LLMResponse(
            text=reply,
            tool_calls=[],
            finish_reason="stop",
            usage=LLMUsage(input_tokens=max(1, len(last_user)), output_tokens=len(reply)),
            provider="mock",
            model=self.model_name,
        )
