"""Tests for AI base types and message construction."""

from __future__ import annotations

from vcaias.ai.base import AIMessage, AIResponse, Role, TokenUsage


class TestAIMessage:
    def test_system_factory(self) -> None:
        msg = AIMessage.system("You are helpful")
        assert msg.role == Role.SYSTEM
        assert msg.content == "You are helpful"

    def test_user_factory(self) -> None:
        msg = AIMessage.user("Hello")
        assert msg.role == Role.USER

    def test_assistant_factory(self) -> None:
        msg = AIMessage.assistant("Hi there")
        assert msg.role == Role.ASSISTANT

    def test_frozen(self) -> None:
        msg = AIMessage.user("test")
        try:
            msg.content = "modified"  # type: ignore
            assert False, "Should raise"
        except AttributeError:
            pass


class TestTokenUsage:
    def test_total_tokens(self) -> None:
        usage = TokenUsage(input_tokens=100, output_tokens=50)
        assert usage.total_tokens == 150

    def test_defaults(self) -> None:
        usage = TokenUsage()
        assert usage.total_tokens == 0


class TestAIResponse:
    def test_basic_response(self) -> None:
        resp = AIResponse(
            content="hello",
            model="test-model",
            provider="test",
            usage=TokenUsage(10, 20),
            latency_ms=150.5,
        )
        assert resp.content == "hello"
        assert resp.provider == "test"
        assert resp.usage.total_tokens == 30
        assert resp.latency_ms == 150.5

    def test_response_without_usage(self) -> None:
        resp = AIResponse(content="hi", model="m", provider="p")
        assert resp.usage is None
        assert resp.latency_ms == 0.0
