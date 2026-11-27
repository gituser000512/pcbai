"""Provider capability matrix and pre-flight capability verification."""
from __future__ import annotations

from typing import Dict, Set

from .base import CapabilityError

PROVIDER_CAPABILITIES: Dict[str, Set[str]] = {
    "openai": {"text", "streaming", "structured_output", "tool_calling", "vision", "embeddings"},
    "anthropic": {"text", "streaming", "structured_output", "tool_calling", "vision"},
    "ollama": {"text", "streaming", "structured_output", "tool_calling", "vision", "embeddings"},
    "litellm": {"text", "streaming", "structured_output", "tool_calling", "vision", "embeddings"},
    "local": {"embeddings"},
    "minilm": {"embeddings"},
    "sentence_transformers": {"embeddings"},
}


def get_capabilities(provider_name: str) -> Set[str]:
    return set(PROVIDER_CAPABILITIES.get(provider_name.lower(), set()))


def assert_capability(provider_name: str, capability: str) -> None:
    caps = get_capabilities(provider_name)
    if capability not in caps:
        raise CapabilityError(
            f"Provider '{provider_name}' does not support capability '{capability}'."
        )
