"""Model-agnostic LLM provider protocol and typed message/tool contracts."""

from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


class ChatMessage(BaseModel):
    """Normalized turn message exchanged with an LLM provider."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant", "tool"]
    content: str = Field(default="")
    tool_call_id: str | None = None
    tool_name: str | None = None
    tool_calls: list[ToolCallProposal] = Field(default_factory=list)


class ToolDefinition(BaseModel):
    """JSON-Schema tool specification exposed to the LLM provider."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    input_schema: dict[str, Any] = Field(default_factory=dict)


class ToolCallProposal(BaseModel):
    """Structured tool call returned by an LLM provider."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    thought_signature: str | None = None


class LLMUsage(BaseModel):
    """Token usage accounting reported by an LLM provider."""

    model_config = ConfigDict(extra="forbid")

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)


class LLMRequest(BaseModel):
    """Bounded model request assembled by the future M4.1 orchestrator."""

    model_config = ConfigDict(extra="forbid")

    system_prompt: str = Field(default="")
    messages: list[ChatMessage] = Field(default_factory=list)
    tools: list[ToolDefinition] = Field(default_factory=list)
    max_output_tokens: int = Field(default=1024, ge=1)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)


class LLMResponse(BaseModel):
    """Structured completion returned by an LLM provider."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    tool_calls: list[ToolCallProposal] = Field(default_factory=list)
    finish_reason: Literal["stop", "tool_calls", "length", "error"] = "stop"
    usage: LLMUsage = Field(default_factory=LLMUsage)
    provider: str = Field(default="unknown", min_length=1)
    model: str = Field(default="unknown", min_length=1)


@runtime_checkable
class LLMProvider(Protocol):
    """Protocol implemented by Gemini and deterministic Mock LLM providers."""

    async def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolDefinition],
        system_prompt: str,
    ) -> LLMResponse:
        """Generate either a natural-language response or tool-call proposals."""
        ...
