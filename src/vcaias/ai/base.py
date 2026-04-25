"""Abstract AI provider interface and shared data types.

All LLM providers (Anthropic, OpenAI, Ollama) implement the AIProvider ABC.
The interface is async-first since LLM calls are I/O-bound.
"""

from __future__ import annotations

import abc
import enum
from dataclasses import dataclass, field
from typing import AsyncIterator


class Role(str, enum.Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


@dataclass(frozen=True)
class AIMessage:
    """A single message in a conversation with an LLM."""

    role: Role
    content: str

    @classmethod
    def system(cls, content: str) -> AIMessage:
        return cls(role=Role.SYSTEM, content=content)

    @classmethod
    def user(cls, content: str) -> AIMessage:
        return cls(role=Role.USER, content=content)

    @classmethod
    def assistant(cls, content: str) -> AIMessage:
        return cls(role=Role.ASSISTANT, content=content)


@dataclass(frozen=True)
class TokenUsage:
    """Token usage statistics from an LLM call."""

    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class AIResponse:
    """Response from an LLM provider."""

    content: str
    model: str
    provider: str
    usage: TokenUsage | None = None
    latency_ms: float = 0.0


class AIProvider(abc.ABC):
    """Abstract interface all LLM providers must implement."""

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Provider identifier (e.g., 'anthropic', 'openai', 'ollama')."""

    @abc.abstractmethod
    async def is_available(self) -> bool:
        """Check if the provider is configured and reachable."""

    @abc.abstractmethod
    async def complete(
        self,
        messages: list[AIMessage],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        response_format: str | None = None,
    ) -> AIResponse:
        """Send a completion request.

        Args:
            messages: Conversation messages.
            model: Override the default model for this call.
            temperature: Sampling temperature (0.0 = deterministic).
            max_tokens: Maximum tokens in the response.
            response_format: Set to "json" to request JSON output.

        Returns:
            The LLM response.

        Raises:
            AIProviderError: On communication or API errors.
        """

    async def complete_stream(
        self,
        messages: list[AIMessage],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
    ) -> AsyncIterator[str]:
        """Streaming variant. Default implementation buffers the full response."""
        response = await self.complete(
            messages, model=model, temperature=temperature, max_tokens=max_tokens
        )
        yield response.content

    async def health_check(self) -> bool:
        """Check if the provider endpoint is reachable."""
        try:
            resp = await self.complete(
                [AIMessage.user("Respond with the single word: OK")],
                max_tokens=10,
            )
            return len(resp.content) > 0
        except Exception:
            return False
