"""Centralized AI service used by all application features."""
from __future__ import annotations

import logging
from typing import Any, Dict, Iterator, Optional

from .base import (
    AIRequest,
    AIResponse,
    AIStreamChunk,
    BaseAIProvider,
    ConfigurationError,
    EmbeddingRequest,
    EmbeddingResponse,
)
from .capabilities import assert_capability
from .config import AIConfig, redact_secret
from .factory import create_provider

logger = logging.getLogger(__name__)


class AIService:
    """Single entry point for text, vision, and embedding AI operations."""

    def __init__(self, config: Optional[AIConfig] = None) -> None:
        self.config = config or AIConfig.from_env()
        self.last_execution: Dict[str, Any] = {}

    def reload(self, env_path: Optional[str] = None) -> None:
        self.config = AIConfig.from_env(env_path=env_path, override=True)

    def _require_enabled(self) -> None:
        if not self.config.ai_enabled:
            raise ConfigurationError("AI_ENABLED is false; AI features are disabled.")

    def _get_text_provider(self, has_images: bool = False) -> BaseAIProvider:
        self._require_enabled()
        task_cfg = self.config.vision if has_images else self.config.text
        return create_provider(
            task_cfg,
            timeout=self.config.request_timeout,
            max_retries=self.config.max_retries,
        )

    def _get_embedding_provider(self) -> BaseAIProvider:
        self._require_enabled()
        return create_provider(
            self.config.embedding,
            timeout=self.config.request_timeout,
            max_retries=self.config.max_retries,
        )

    def generate(self, request: AIRequest) -> AIResponse:
        has_images = any(bool(m.images) for m in request.messages)
        provider = self._get_text_provider(has_images=has_images)
        if has_images:
            assert_capability(provider.provider_name, "vision")
        else:
            assert_capability(provider.provider_name, "text")
        if request.response_format == "json" or request.json_schema:
            assert_capability(provider.provider_name, "structured_output")
        if request.tools:
            assert_capability(provider.provider_name, "tool_calling")

        if request.temperature is None:
            request.temperature = self.config.temperature

        resp = provider.generate(request)
        self.last_execution = {"provider": resp.provider, "model": resp.model, "task": "vision" if has_images else "text"}
        logger.info("AI generate completed provider=%s model=%s", resp.provider, resp.model)
        return resp

    def stream(self, request: AIRequest) -> Iterator[AIStreamChunk]:
        has_images = any(bool(m.images) for m in request.messages)
        provider = self._get_text_provider(has_images=has_images)
        assert_capability(provider.provider_name, "streaming")
        if has_images:
            assert_capability(provider.provider_name, "vision")
        if request.temperature is None:
            request.temperature = self.config.temperature
        self.last_execution = {"provider": provider.provider_name, "model": provider.model, "task": "stream"}
        return provider.stream(request)

    def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        provider = self._get_embedding_provider()
        assert_capability(provider.provider_name, "embeddings")
        resp = provider.embed(request)
        self.last_execution = {"provider": resp.provider, "model": resp.model, "task": "embeddings"}
        logger.info("AI embed completed provider=%s model=%s dims=%d", resp.provider, resp.model, resp.dimensions)
        return resp

    def check_embedding_compatibility(self, index_metadata: Dict[str, Any]) -> Dict[str, Any]:
        """Verify whether current embedding config matches a stored vector index."""
        cur_p = self.config.embedding.provider
        cur_m = self.config.embedding.model
        idx_p = index_metadata.get("provider")
        idx_m = index_metadata.get("model")
        compatible = (idx_p == cur_p) and (idx_m == cur_m)
        return {
            "compatible": compatible,
            "current": {"provider": cur_p, "model": cur_m},
            "index": {"provider": idx_p, "model": idx_m, "dimensions": index_metadata.get("dimensions")},
            "requires_reembedding": not compatible,
        }

    def get_status(self) -> Dict[str, Any]:
        """Return safe configuration summary with redacted secrets."""
        return {
            "ai_enabled": self.config.ai_enabled,
            "text": {
                "provider": self.config.text.provider,
                "model": self.config.text.model,
                "api_key": redact_secret(self.config.text.api_key),
                "base_url": self.config.text.base_url,
            },
            "vision": {
                "provider": self.config.vision.provider,
                "model": self.config.vision.model,
                "api_key": redact_secret(self.config.vision.api_key),
                "base_url": self.config.vision.base_url,
            },
            "embedding": {
                "provider": self.config.embedding.provider,
                "model": self.config.embedding.model,
                "api_key": redact_secret(self.config.embedding.api_key),
                "base_url": self.config.embedding.base_url,
            },
        }
