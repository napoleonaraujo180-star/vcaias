"""Ollama local model LLM provider."""

from __future__ import annotations

import time
from typing import AsyncIterator

from vcaias.ai.base import AIMessage, AIProvider, AIResponse, Role, TokenUsage
from vcaias.utils.errors import AIProviderError
from vcaias.utils.logging import get_logger

logger = get_logger("ai.ollama")

DEFAULT_MODEL = "codellama:13b"
DEFAULT_HOST = "http://localhost:11434"


class OllamaProvider(AIProvider):
    """Ollama provider for local model inference."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        host: str = DEFAULT_HOST,
    ) -> None:
        self._model = model
        self._host = host
        self._client = None

    @property
    def name(self) -> str:
        return "ollama"

    def _get_client(self):
        """Lazy-initialize the Ollama client."""
        if self._client is None:
            try:
                import ollama

                self._client = ollama.AsyncClient(host=self._host)
            except ImportError:
                raise AIProviderError(
                    "ollama package not installed. Run: pip install vcaias[ai]",
                    provider=self.name,
                )
        return self._client

    async def is_available(self) -> bool:
        try:
            client = self._get_client()
            # Try listing models to verify connectivity
            await client.list()
            return True
        except Exception:
            logger.debug("Ollama not available at %s", self._host)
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

        ollama_messages = []
        for msg in messages:
            ollama_messages.append({"role": msg.role.value, "content": msg.content})

        try:
            start = time.perf_counter()

            kwargs: dict = {
                "model": use_model,
                "messages": ollama_messages,
                "options": {
                    "temperature": temperature,
                    "num_predict": max_tokens,
                },
            }
            if response_format == "json":
                kwargs["format"] = "json"

            response = await client.chat(**kwargs)
            latency = (time.perf_counter() - start) * 1000

            content = response["message"]["content"]

            usage = None
            if "prompt_eval_count" in response:
                usage = TokenUsage(
                    input_tokens=response.get("prompt_eval_count", 0),
                    output_tokens=response.get("eval_count", 0),
                )

            return AIResponse(
                content=content,
                model=use_model,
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

        ollama_messages = []
        for msg in messages:
            ollama_messages.append({"role": msg.role.value, "content": msg.content})

        try:
            stream = await client.chat(
                model=use_model,
                messages=ollama_messages,
                options={"temperature": temperature, "num_predict": max_tokens},
                stream=True,
            )
            async for chunk in stream:
                if chunk["message"]["content"]:
                    yield chunk["message"]["content"]
        except Exception as e:
            raise AIProviderError(str(e), provider=self.name) from e
