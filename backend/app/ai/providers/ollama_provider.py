"""Ollama local model provider adapter."""
from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List

import httpx

from ..base import (
    AIRequest,
    AIResponse,
    AIStreamChunk,
    AIToolCall,
    BaseAIProvider,
    EmbeddingRequest,
    EmbeddingResponse,
    ProviderError,
)


class OllamaProvider(BaseAIProvider):
    provider_name = "ollama"

    def _to_ollama_messages(self, request: AIRequest) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for m in request.messages:
            item: Dict[str, Any] = {"role": m.role, "content": m.content}
            if m.images:
                item["images"] = [
                    img.split(",", 1)[1] if img.startswith("data:") else img
                    for img in m.images
                ]
            out.append(item)
        return out

    def generate(self, request: AIRequest) -> AIResponse:
        url = f"{self.base_url}/api/chat"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": self._to_ollama_messages(request),
            "stream": False,
        }
        if request.response_format == "json" or request.json_schema:
            payload["format"] = request.json_schema or "json"
        if request.tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in request.tools
            ]
        if request.temperature is not None:
            payload["options"] = {"temperature": request.temperature}

        last_err: Exception | None = None
        for _ in range(self.max_retries + 1):
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(url, json=payload)
                if resp.status_code >= 500:
                    last_err = ProviderError(self.provider_name, resp.text, resp.status_code)
                    continue
                if resp.status_code >= 400:
                    raise ProviderError(self.provider_name, resp.text, resp.status_code)
                data = resp.json()
                msg = data.get("message") or {}
                tool_calls: List[AIToolCall] = []
                for idx, tc in enumerate(msg.get("tool_calls") or []):
                    fn = tc.get("function") or {}
                    tool_calls.append(
                        AIToolCall(
                            id=f"ollama_tc_{idx}",
                            name=fn.get("name", ""),
                            arguments=fn.get("arguments") or {},
                        )
                    )
                return AIResponse(
                    content=msg.get("content") or "",
                    provider=self.provider_name,
                    model=data.get("model", self.model),
                    tool_calls=tool_calls,
                    raw_metadata={"done_reason": data.get("done_reason")},
                )
            except httpx.HTTPError as exc:
                last_err = ProviderError(self.provider_name, str(exc))
        raise last_err or ProviderError(self.provider_name, "Request failed")

    def stream(self, request: AIRequest) -> Iterator[AIStreamChunk]:
        url = f"{self.base_url}/api/chat"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": self._to_ollama_messages(request),
            "stream": True,
        }
        with httpx.Client(timeout=self.timeout) as client:
            with client.stream("POST", url, json=payload) as resp:
                if resp.status_code >= 400:
                    raise ProviderError(self.provider_name, resp.read().decode("utf-8", "replace"), resp.status_code)
                for line in resp.iter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    delta = (data.get("message") or {}).get("content") or ""
                    done = bool(data.get("done"))
                    if delta or done:
                        yield AIStreamChunk(delta=delta, done=done, provider=self.provider_name, model=self.model)

    def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        url = f"{self.base_url}/api/embed"
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, json={"model": self.model, "input": request.texts})
        if resp.status_code >= 400:
            raise ProviderError(self.provider_name, resp.text, resp.status_code)
        data = resp.json()
        vectors = data.get("embeddings") or []
        dims = len(vectors[0]) if vectors else 0
        return EmbeddingResponse(vectors=vectors, provider=self.provider_name, model=self.model, dimensions=dims)

    def health_check(self) -> Dict[str, Any]:
        url = f"{self.base_url}/api/tags"
        try:
            with httpx.Client(timeout=min(self.timeout, 5.0)) as client:
                resp = client.get(url)
            return {"reachable": resp.status_code < 500, "status_code": resp.status_code}
        except httpx.HTTPError as exc:
            return {"reachable": False, "error": str(exc)}
