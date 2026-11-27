"""Provider factory with strict validation and no silent fallback."""
from __future__ import annotations

from .base import BaseAIProvider, ConfigurationError
from .config import TaskProviderConfig
from .providers.anthropic_provider import AnthropicProvider
from .providers.litellm_provider import LiteLLMProvider
from .providers.local_embedding_provider import LocalEmbeddingProvider
from .providers.ollama_provider import OllamaProvider
from .providers.openai_provider import OpenAIProvider

SUPPORTED_PROVIDERS = {"openai", "anthropic", "ollama", "litellm", "local", "minilm", "sentence_transformers"}


def create_provider(
    cfg: TaskProviderConfig,
    timeout: float = 120.0,
    max_retries: int = 2,
) -> BaseAIProvider:
    """Instantiate a validated AI provider adapter from TaskProviderConfig."""
    name = (cfg.provider or "").strip().lower()
    if name not in SUPPORTED_PROVIDERS:
        raise ConfigurationError(
            f"Unsupported AI provider '{cfg.provider}'. Must be one of: {sorted(SUPPORTED_PROVIDERS)}"
        )
    if not cfg.model:
        raise ConfigurationError(f"Model name is required for provider '{name}'.")
    if name in ("openai", "anthropic") and not cfg.api_key:
        raise ConfigurationError(f"API key is required for provider '{name}'.")

    if name == "openai":
        return OpenAIProvider(cfg.model, cfg.api_key, cfg.base_url, timeout, max_retries)
    if name == "anthropic":
        return AnthropicProvider(cfg.model, cfg.api_key, cfg.base_url, timeout, max_retries)
    if name == "ollama":
        return OllamaProvider(cfg.model, cfg.api_key, cfg.base_url, timeout, max_retries)
    if name in ("local", "minilm", "sentence_transformers"):
        return LocalEmbeddingProvider(cfg.model, cfg.api_key, cfg.base_url, timeout, max_retries)
    return LiteLLMProvider(cfg.model, cfg.api_key, cfg.base_url, timeout, max_retries)
