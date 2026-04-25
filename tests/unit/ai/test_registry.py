"""Tests for the AI provider registry and fallback chain."""

from __future__ import annotations

import pytest

from vcaias.ai.base import AIMessage, AIProvider, AIResponse, TokenUsage
from vcaias.ai.registry import ProviderRegistry
from vcaias.utils.errors import AIProviderError


class MockProvider(AIProvider):
    """A mock provider for testing."""

    def __init__(
        self,
        provider_name: str = "mock",
        available: bool = True,
        response_content: str = '{"findings": []}',
        should_fail: bool = False,
    ) -> None:
        self._name = provider_name
        self._available = available
        self._response_content = response_content
        self._should_fail = should_fail
        self.call_count = 0

    @property
    def name(self) -> str:
        return self._name

    async def is_available(self) -> bool:
        return self._available

    async def complete(self, messages, **kwargs) -> AIResponse:
        self.call_count += 1
        if self._should_fail:
            raise AIProviderError("Mock failure", provider=self._name)
        return AIResponse(
            content=self._response_content,
            model="mock-model",
            provider=self._name,
            usage=TokenUsage(input_tokens=10, output_tokens=20),
            latency_ms=100.0,
        )


class TestProviderRegistry:
    def test_register_and_get(self) -> None:
        registry = ProviderRegistry()
        provider = MockProvider("test")
        registry.register(provider)
        assert registry.get("test") is provider

    def test_get_nonexistent(self) -> None:
        registry = ProviderRegistry()
        assert registry.get("nonexistent") is None

    def test_provider_names(self) -> None:
        registry = ProviderRegistry()
        registry.register(MockProvider("a"))
        registry.register(MockProvider("b"))
        assert sorted(registry.provider_names) == ["a", "b"]

    @pytest.mark.asyncio
    async def test_complete_with_primary(self) -> None:
        registry = ProviderRegistry()
        primary = MockProvider("primary", response_content="primary response")
        fallback = MockProvider("fallback", response_content="fallback response")
        registry.register(primary)
        registry.register(fallback)
        registry.set_primary("primary")

        result = await registry.complete_with_fallback([AIMessage.user("test")])
        assert result is not None
        assert result.content == "primary response"
        assert primary.call_count == 1
        assert fallback.call_count == 0

    @pytest.mark.asyncio
    async def test_fallback_on_primary_failure(self) -> None:
        registry = ProviderRegistry()
        primary = MockProvider("primary", should_fail=True)
        fallback = MockProvider("fallback", response_content="fallback works")
        registry.register(primary)
        registry.register(fallback)
        registry.set_primary("primary")
        registry.set_fallback_order(["fallback"])

        result = await registry.complete_with_fallback([AIMessage.user("test")])
        assert result is not None
        assert result.content == "fallback works"
        assert primary.call_count == 1
        assert fallback.call_count == 1

    @pytest.mark.asyncio
    async def test_fallback_on_primary_unavailable(self) -> None:
        registry = ProviderRegistry()
        primary = MockProvider("primary", available=False)
        fallback = MockProvider("fallback", response_content="fallback works")
        registry.register(primary)
        registry.register(fallback)
        registry.set_primary("primary")
        registry.set_fallback_order(["fallback"])

        result = await registry.complete_with_fallback([AIMessage.user("test")])
        assert result is not None
        assert result.content == "fallback works"
        assert primary.call_count == 0  # skipped, not called

    @pytest.mark.asyncio
    async def test_all_providers_fail_returns_none(self) -> None:
        registry = ProviderRegistry()
        registry.register(MockProvider("a", should_fail=True))
        registry.register(MockProvider("b", should_fail=True))
        registry.set_primary("a")
        registry.set_fallback_order(["b"])

        result = await registry.complete_with_fallback([AIMessage.user("test")])
        assert result is None

    @pytest.mark.asyncio
    async def test_no_providers_returns_none(self) -> None:
        registry = ProviderRegistry()
        result = await registry.complete_with_fallback([AIMessage.user("test")])
        assert result is None

    @pytest.mark.asyncio
    async def test_fallback_order_respected(self) -> None:
        registry = ProviderRegistry()
        a = MockProvider("a", should_fail=True)
        b = MockProvider("b", should_fail=True)
        c = MockProvider("c", response_content="c works")
        registry.register(a)
        registry.register(b)
        registry.register(c)
        registry.set_primary("a")
        registry.set_fallback_order(["b", "c"])

        result = await registry.complete_with_fallback([AIMessage.user("test")])
        assert result is not None
        assert result.content == "c works"
        assert a.call_count == 1
        assert b.call_count == 1
        assert c.call_count == 1
