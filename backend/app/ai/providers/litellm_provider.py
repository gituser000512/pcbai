"""LiteLLM gateway provider adapter (OpenAI-compatible REST API)."""
from __future__ import annotations

from .openai_provider import OpenAIProvider


class LiteLLMProvider(OpenAIProvider):
    provider_name = "litellm"
