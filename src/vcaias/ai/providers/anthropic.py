"""Anthropic Claude LLM provider."""

from __future__ import annotations

import os
import time
from typing import AsyncIterator

from vcaias.ai.base import AIMessage, AIProvider, AIResponse, Role, TokenUsage
from vcaias.utils.errors import AIProviderError
from vcaias.utils.logging import get_logger

logger = get_logger("ai.anthropic")

DEFAULT_MODEL = "claude-sonnet-4-20250514"


class AnthropicProvider(AIProvider):
    """Anthropic Claude provider using the anthropic SDK."""

    def __init__(
        self,
        api_key: str | None = None,
        api_key_env: str = "ANTHROPIC_API_KEY",
        model: str = DEFAULT_MODEL,
    ) -> None:
        self._api_key = api_key or os.environ.get(api_key_env, "")
        self._model = model
        self._client = None

    @property
    def name(self) -> str:
        return "anthropic"

    def _get_client(self):
        """Lazy-initialize the Anthropic client."""
        if self._client is None:
            try:
                import anthropic

                self._client = anthropic.AsyncAnthropic(api_key=self._api_key)
            except ImportError:
                raise AIProviderError(
                    "anthropic package not installed. Run: pip install vcaias[ai]",
                    provider=self.name,
                )
        return self._client

    async def is_available(self) -> bool:
        if not self._api_key:
            logger.debug("Anthropic API key not configured")
            return False
        try:
            self._get_client()
            return True
        except AIProviderError:
            return False

    async def complete(
        self,
        messages: list[AIMessage],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        response_format: str | None = None,
    ) -> AIResponse:
        client = self._get_client()
        use_model = model or self._model

        # Separate system message from conversation messages
        system_content = ""
        conversation = []
        for msg in messages:
            if msg.role == Role.SYSTEM:
                system_content += msg.content + "\n"
            else:
                conversation.append({"role": msg.role.value, "content": msg.content})

        if not conversation:
            conversation = [{"role": "user", "content": "Hello"}]

        # Add JSON instruction to system prompt if requested
        if response_format == "json" and system_content:
            system_content += "\nYou MUST respond with valid JSON only. No markdown, no explanation outside the JSON."
        elif response_format == "json":
            system_content = "You MUST respond with valid JSON only. No markdown, no explanation outside the JSON."

        try:
            start = time.perf_counter()
            kwargs = {
                "model": use_model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": conversation,
            }
            if system_content.strip():
                kwargs["system"] = system_content.strip()

            response = await client.messages.create(**kwargs)
            latency = (time.perf_counter() - start) * 1000

            content = response.content[0].text if response.content else ""
            usage = TokenUsage(
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
            )

            return AIResponse(
                content=content,
                model=response.model,
                provider=self.name,
                usage=usage,
                latency_ms=latency,
            )
        except Exception as e:
            raise AIProviderError(str(e), provider=self.name) from e

    async def complete_stream(
        self,
        messages: list[AIMessage],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
    ) -> AsyncIterator[str]:
        client = self._get_client()
        use_model = model or self._model

        system_content = ""
        conversation = []
        for msg in messages:
            if msg.role == Role.SYSTEM:
                system_content += msg.content + "\n"
            else:
                conversation.append({"role": msg.role.value, "content": msg.content})

        if not conversation:
            conversation = [{"role": "user", "content": "Hello"}]

        try:
            kwargs = {
                "model": use_model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": conversation,
            }
            if system_content.strip():
                kwargs["system"] = system_content.strip()

            async with client.messages.stream(**kwargs) as stream:
                async for text in stream.text_stream:
                    yield text
        except Exception as e:
            raise AIProviderError(str(e), provider=self.name) from e
