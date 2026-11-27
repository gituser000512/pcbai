"""Local MiniLM / SentenceTransformer embedding provider (no paid API calls)."""
from __future__ import annotations

from typing import Any, Dict, Iterator

from ..base import (
    AIRequest,
    AIResponse,
    AIStreamChunk,
    BaseAIProvider,
    CapabilityError,
    EmbeddingRequest,
    EmbeddingResponse,
    ProviderError,
)


class LocalEmbeddingProvider(BaseAIProvider):
    provider_name = "local"
    _model_cache: Dict[str, Any] = {}

    def generate(self, request: AIRequest) -> AIResponse:
        raise CapabilityError("Local embedding provider does not support text generation.")

    def stream(self, request: AIRequest) -> Iterator[AIStreamChunk]:
        raise CapabilityError("Local embedding provider does not support streaming.")

    def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise ProviderError(
                self.provider_name,
                f"sentence-transformers is required for local MiniLM embeddings: {exc}",
            ) from exc

        model_name = self.model or "all-MiniLM-L6-v2"
        if model_name not in self._model_cache:
            self._model_cache[model_name] = SentenceTransformer(model_name)
        st = self._model_cache[model_name]
        vecs = st.encode(request.texts, convert_to_numpy=True).tolist()
        dims = len(vecs[0]) if vecs else 0
        return EmbeddingResponse(
            vectors=vecs,
            provider=self.provider_name,
            model=model_name,
            dimensions=dims,
        )

    def health_check(self) -> Dict[str, Any]:
        try:
            import sentence_transformers  # noqa: F401
            return {"reachable": True, "local": True}
        except ImportError:
            return {"reachable": False, "error": "sentence-transformers package not installed"}
