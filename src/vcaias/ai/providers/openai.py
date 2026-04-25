"""OpenAI GPT LLM provider."""

from __future__ import annotations

import os
import time
from typing import AsyncIterator

from vcaias.ai.base import AIMessage, AIProvider, AIResponse, Role, TokenUsage
from vcaias.utils.errors import AIProviderError
from vcaias.utils.logging import get_logger

logger = get_logger("ai.openai")

DEFAULT_MODEL = "gpt-4o"


class OpenAIProvider(AIProvider):
    """OpenAI GPT provider using the openai SDK."""

    def __init__(
        self,
        api_key: str | None = None,
        api_key_env: str = "OPENAI_API_KEY",
        model: str = DEFAULT_MODEL,
    ) -> None:
        self._api_key = api_key or os.environ.get(api_key_env, "")
        self._model = model
        self._client = None

    @property
    def name(self) -> str:
        return "openai"

    def _get_client(self):
        """Lazy-initialize the OpenAI client."""
        if self._client is None:
            try:
                import openai

                self._client = openai.AsyncOpenAI(api_key=self._api_key)
            except ImportError:
                raise AIProviderError(
                    "openai package not installed. Run: pip install vcaias[ai]",
                    provider=self.name,
                )
        return self._client

    async def is_available(self) -> bool:
        if not self._api_key:
            logger.debug("OpenAI API key not configured")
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

        oai_messages = []
        for msg in messages:
            oai_messages.append({"role": msg.role.value, "content": msg.content})

        try:
            start = time.perf_counter()
            kwargs: dict = {
                "model": use_model,
                "messages": oai_messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if response_format == "json":
                kwargs["response_format"] = {"type": "json_object"}

            response = await client.chat.completions.create(**kwargs)
            latency = (time.perf_counter() - start) * 1000

            choice = response.choices[0]
            content = choice.message.content or ""

            usage = None
            if response.usage:
                usage = TokenUsage(
                    input_tokens=response.usage.prompt_tokens,
                    output_tokens=response.usage.completion_tokens,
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

        oai_messages = []
        for msg in messages:
            oai_messages.append({"role": msg.role.value, "content": msg.content})

        try:
            stream = await client.chat.completions.create(
                model=use_model,
                messages=oai_messages,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )
            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except Exception as e:
            raise AIProviderError(str(e), provider=self.name) from e
