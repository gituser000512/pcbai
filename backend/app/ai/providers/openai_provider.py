"""OpenAI REST API provider adapter (also base for OpenAI-compatible gateways)."""
from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List

import httpx

from ..base import (
    AIMessage,
    AIRequest,
    AIResponse,
    AIStreamChunk,
    AIToolCall,
    BaseAIProvider,
    EmbeddingRequest,
    EmbeddingResponse,
    ProviderError,
)


def _to_openai_messages(messages: List[AIMessage]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for m in messages:
        if m.images:
            parts: List[Dict[str, Any]] = [{"type": "text", "text": m.content}]
            for img in m.images:
                url = img if img.startswith(("http://", "https://", "data:")) else f"data:image/png;base64,{img}"
                parts.append({"type": "image_url", "image_url": {"url": url}})
            out.append({"role": m.role, "content": parts})
        else:
            out.append({"role": m.role, "content": m.content})
    return out


class OpenAIProvider(BaseAIProvider):
    provider_name = "openai"

    def _headers(self) -> Dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _post(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}{path}"
        last_err: Exception | None = None
        for _ in range(self.max_retries + 1):
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(url, headers=self._headers(), json=payload)
                if resp.status_code >= 500:
                    last_err = ProviderError(self.provider_name, resp.text, resp.status_code)
                    continue
                if resp.status_code >= 400:
                    raise ProviderError(self.provider_name, resp.text, resp.status_code)
                return resp.json()
            except httpx.HTTPError as exc:
                last_err = ProviderError(self.provider_name, str(exc))
        raise last_err or ProviderError(self.provider_name, "Request failed")

    def generate(self, request: AIRequest) -> AIResponse:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": _to_openai_messages(request.messages),
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.response_format == "json" or request.json_schema:
            payload["response_format"] = {"type": "json_object"}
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

        data = self._post("/chat/completions", payload)
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        tool_calls: List[AIToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args_raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(args_raw) if isinstance(args_raw, str) else args_raw
            except json.JSONDecodeError:
                args = {"raw": args_raw}
            tool_calls.append(AIToolCall(id=tc.get("id", ""), name=fn.get("name", ""), arguments=args))

        return AIResponse(
            content=msg.get("content") or "",
            provider=self.provider_name,
            model=data.get("model", self.model),
            tool_calls=tool_calls,
            usage=data.get("usage") or {},
            raw_metadata={"id": data.get("id"), "finish_reason": choice.get("finish_reason")},
        )

    def stream(self, request: AIRequest) -> Iterator[AIStreamChunk]:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": _to_openai_messages(request.messages),
            "stream": True,
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        url = f"{self.base_url}/chat/completions"
        with httpx.Client(timeout=self.timeout) as client:
            with client.stream("POST", url, headers=self._headers(), json=payload) as resp:
                if resp.status_code >= 400:
                    raise ProviderError(self.provider_name, resp.read().decode("utf-8", "replace"), resp.status_code)
                for line in resp.iter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    chunk_str = line[6:].strip()
                    if chunk_str == "[DONE]":
                        yield AIStreamChunk(delta="", done=True, provider=self.provider_name, model=self.model)
                        break
                    data = json.loads(chunk_str)
                    delta = ((data.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                    if delta:
                        yield AIStreamChunk(delta=delta, done=False, provider=self.provider_name, model=self.model)

    def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        data = self._post("/embeddings", {"model": self.model, "input": request.texts})
        vectors = [item["embedding"] for item in data.get("data", [])]
        dims = len(vectors[0]) if vectors else 0
        return EmbeddingResponse(
            vectors=vectors,
            provider=self.provider_name,
            model=data.get("model", self.model),
            dimensions=dims,
        )

    def health_check(self) -> Dict[str, Any]:
        url = f"{self.base_url}/models"
        try:
            with httpx.Client(timeout=min(self.timeout, 10.0)) as client:
                resp = client.get(url, headers=self._headers())
            return {"reachable": resp.status_code < 500, "status_code": resp.status_code}
        except httpx.HTTPError as exc:
            return {"reachable": False, "error": str(exc)}
