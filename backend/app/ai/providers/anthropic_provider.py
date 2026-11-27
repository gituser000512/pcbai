"""Anthropic Claude Messages API provider adapter."""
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
    CapabilityError,
    EmbeddingRequest,
    EmbeddingResponse,
    ProviderError,
)


class AnthropicProvider(BaseAIProvider):
    provider_name = "anthropic"

    def _headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }

    def _build_payload(self, request: AIRequest, stream: bool = False) -> Dict[str, Any]:
        system_parts: List[str] = []
        msgs: List[Dict[str, Any]] = []
        for m in request.messages:
            if m.role == "system":
                system_parts.append(m.content)
                continue
            if m.images:
                blocks: List[Dict[str, Any]] = []
                for img in m.images:
                    if img.startswith(("http://", "https://")):
                        blocks.append({"type": "image", "source": {"type": "url", "url": img}})
                    else:
                        b64 = img.split(",", 1)[1] if img.startswith("data:") else img
                        blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}})
                blocks.append({"type": "text", "text": m.content})
                msgs.append({"role": m.role, "content": blocks})
            else:
                msgs.append({"role": m.role, "content": m.content})

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": msgs,
            "max_tokens": request.max_tokens or 1024,
        }
        if system_parts:
            payload["system"] = "\n".join(system_parts)
        if request.temperature is not None and "-5-" not in self.model:
            payload["temperature"] = request.temperature
        if request.tools:
            payload["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters}
                for t in request.tools
            ]
        if stream:
            payload["stream"] = True
        return payload

    def generate(self, request: AIRequest) -> AIResponse:
        url = f"{self.base_url}/v1/messages"
        payload = self._build_payload(request, stream=False)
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
                data = resp.json()
                text_parts: List[str] = []
                tool_calls: List[AIToolCall] = []
                for block in data.get("content", []):
                    if block.get("type") == "text":
                        text_parts.append(block.get("text", ""))
                    elif block.get("type") == "tool_use":
                        tool_calls.append(
                            AIToolCall(
                                id=block.get("id", ""),
                                name=block.get("name", ""),
                                arguments=block.get("input") or {},
                            )
                        )
                return AIResponse(
                    content="".join(text_parts),
                    provider=self.provider_name,
                    model=data.get("model", self.model),
                    tool_calls=tool_calls,
                    usage=data.get("usage") or {},
                    raw_metadata={"id": data.get("id"), "stop_reason": data.get("stop_reason")},
                )
            except httpx.HTTPError as exc:
                last_err = ProviderError(self.provider_name, str(exc))
        raise last_err or ProviderError(self.provider_name, "Request failed")

    def stream(self, request: AIRequest) -> Iterator[AIStreamChunk]:
        url = f"{self.base_url}/v1/messages"
        payload = self._build_payload(request, stream=True)
        with httpx.Client(timeout=self.timeout) as client:
            with client.stream("POST", url, headers=self._headers(), json=payload) as resp:
                if resp.status_code >= 400:
                    raise ProviderError(self.provider_name, resp.read().decode("utf-8", "replace"), resp.status_code)
                for line in resp.iter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    data = json.loads(line[6:])
                    if data.get("type") == "content_block_delta":
                        delta = (data.get("delta") or {}).get("text") or ""
                        if delta:
                            yield AIStreamChunk(delta=delta, done=False, provider=self.provider_name, model=self.model)
                    elif data.get("type") == "message_stop":
                        yield AIStreamChunk(delta="", done=True, provider=self.provider_name, model=self.model)
                        break

    def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        raise CapabilityError("Anthropic does not provide a native embeddings API.")

    def health_check(self) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/models"
        try:
            with httpx.Client(timeout=min(self.timeout, 10.0)) as client:
                resp = client.get(url, headers=self._headers())
            return {"reachable": resp.status_code < 500, "status_code": resp.status_code}
        except httpx.HTTPError as exc:
            return {"reachable": False, "error": str(exc)}
