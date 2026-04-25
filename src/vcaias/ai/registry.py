"""Provider registry with fallback chain and graceful degradation."""

from __future__ import annotations

from vcaias.ai.base import AIMessage, AIProvider, AIResponse
from vcaias.config.schema import AIConfig, ProviderConfig
from vcaias.utils.errors import AIProviderError
from vcaias.utils.logging import get_logger

logger = get_logger("ai.registry")


class ProviderRegistry:
    """Manages AI provider instances and implements fallback logic.

    The registry tries providers in order: primary first, then the fallback
    chain. If all providers fail, returns None (graceful degradation).
    """

    def __init__(self) -> None:
        self._providers: dict[str, AIProvider] = {}
        self._primary: str = ""
        self._fallback_order: list[str] = []

    def register(self, provider: AIProvider) -> None:
        """Register a provider instance."""
        self._providers[provider.name] = provider
        logger.debug("Registered AI provider: %s", provider.name)

    def get(self, name: str) -> AIProvider | None:
        """Get a provider by name."""
        return self._providers.get(name)

    def set_primary(self, name: str) -> None:
        """Set the primary provider."""
        self._primary = name

    def set_fallback_order(self, order: list[str]) -> None:
        """Set the fallback order for providers."""
        self._fallback_order = order

    @property
    def provider_names(self) -> list[str]:
        """List all registered provider names."""
        return list(self._providers.keys())

    def _get_ordered_providers(self) -> list[AIProvider]:
        """Return providers in priority order: primary, then fallbacks."""
        ordered = []
        if self._primary and self._primary in self._providers:
            ordered.append(self._providers[self._primary])

        for name in self._fallback_order:
            if name in self._providers and name != self._primary:
                ordered.append(self._providers[name])

        # Add any remaining registered providers not in the explicit order
        for name, provider in self._providers.items():
            if provider not in ordered:
                ordered.append(provider)

        return ordered

    async def complete_with_fallback(
        self,
        messages: list[AIMessage],
        **kwargs,
    ) -> AIResponse | None:
        """Try providers in order until one succeeds.

        Returns None if all providers fail (graceful degradation).
        The caller should handle None by proceeding with static analysis only.
        """
        providers = self._get_ordered_providers()

        if not providers:
            logger.warning("No AI providers registered")
            return None

        last_error: Exception | None = None
        for provider in providers:
            try:
                if not await provider.is_available():
                    logger.debug("Provider %s not available, skipping", provider.name)
                    continue

                logger.debug("Trying provider: %s", provider.name)
                response = await provider.complete(messages, **kwargs)
                logger.debug(
                    "Provider %s succeeded (%.0fms)",
                    provider.name,
                    response.latency_ms,
                )
                return response
            except AIProviderError as e:
                logger.warning("Provider %s failed: %s", provider.name, e)
                last_error = e
                continue
            except Exception as e:
                logger.warning("Provider %s unexpected error: %s", provider.name, e)
                last_error = e
                continue

        if last_error:
            logger.error("All AI providers failed. Last error: %s", last_error)
        else:
            logger.warning("No available AI providers found")
        return None


def create_registry_from_config(config: AIConfig) -> ProviderRegistry:
    """Build a ProviderRegistry from the AI configuration section."""
    registry = ProviderRegistry()

    for provider_name, provider_config in config.providers.items():
        provider = _create_provider(provider_name, provider_config)
        if provider:
            registry.register(provider)

    registry.set_primary(config.primary_provider)
    registry.set_fallback_order(config.fallback_order)

    return registry


def _create_provider(name: str, config: ProviderConfig) -> AIProvider | None:
    """Create a provider instance from config. Returns None if SDK not installed."""
    try:
        if name == "anthropic":
            from vcaias.ai.providers.anthropic import AnthropicProvider

            return AnthropicProvider(
                api_key_env=config.api_key_env or "ANTHROPIC_API_KEY",
                model=config.model or "claude-sonnet-4-20250514",
            )
        elif name == "openai":
            from vcaias.ai.providers.openai import OpenAIProvider

            return OpenAIProvider(
                api_key_env=config.api_key_env or "OPENAI_API_KEY",
                model=config.model or "gpt-4o",
            )
        elif name == "ollama":
            from vcaias.ai.providers.ollama import OllamaProvider

            return OllamaProvider(
                model=config.model or "codellama:13b",
                host=config.host or "http://localhost:11434",
            )
        else:
            logger.warning("Unknown provider: %s", name)
            return None
    except AIProviderError as e:
        logger.warning("Cannot create provider %s: %s", name, e)
        return None
