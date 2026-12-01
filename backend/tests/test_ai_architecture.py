"""Automated tests for the centralized .env-driven multi-provider AI architecture."""
from __future__ import annotations

import json
import os
import pathlib
import sys
from unittest.mock import MagicMock, patch

import httpx
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.ai.base import (
    AIMessage,
    AIRequest,
    AITool,
    CapabilityError,
    ConfigurationError,
    EmbeddingRequest,
    ProviderError,
)
from app.ai.config import AIConfig, redact_secret
from app.ai.health import validate_ai_configuration
from app.ai.service import AIService


@pytest.fixture(autouse=True)
def clean_environment():
    old_env = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(old_env)


def _write_env(tmp_path: pathlib.Path, content: str) -> pathlib.Path:
    p = tmp_path / ".env"
    p.write_text(content, encoding="utf-8")
    return p


def test_env_provider_switching_openai_claude_ollama_litellm(tmp_path, monkeypatch):
    for k in (
        "LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY", "LLM_BASE_URL",
        "LLM_VISION_PROVIDER", "LLM_VISION_MODEL", "LLM_VISION_API_KEY",
        "EMBEDDING_PROVIDER", "EMBEDDING_MODEL", "EMBEDDING_API_KEY",
        "LITELLM_API_KEY",
    ):
        monkeypatch.delenv(k, raising=False)

    # Test A: OpenAI
    env_a = _write_env(tmp_path, "LLM_PROVIDER=openai\nLLM_MODEL=gpt-4o\nLLM_API_KEY=sk-test-12345678\n")
    svc = AIService(AIConfig.from_env(env_a, override=True))
    assert svc.config.text.provider == "openai"
    assert svc.config.text.model == "gpt-4o"

    # Test B: Anthropic Claude
    env_b = _write_env(tmp_path, "LLM_PROVIDER=anthropic\nLLM_MODEL=claude-3-7-sonnet\nLLM_API_KEY=sk-ant-12345678\n")
    svc.reload(env_b)
    assert svc.config.text.provider == "anthropic"
    assert svc.config.text.model == "claude-3-7-sonnet"

    # Test C: Ollama
    env_c = _write_env(tmp_path, "LLM_PROVIDER=ollama\nLLM_MODEL=qwen3:8b\nOLLAMA_BASE_URL=http://localhost:11434\n")
    svc.reload(env_c)
    assert svc.config.text.provider == "ollama"
    assert svc.config.text.model == "qwen3:8b"

    # Test D: LiteLLM
    env_d = _write_env(tmp_path, "LLM_PROVIDER=litellm\nLLM_MODEL=alias-1\nLITELLM_BASE_URL=http://localhost:4000\nLITELLM_API_KEY=sk-litellm-9999\n")
    svc.reload(env_d)
    assert svc.config.text.provider == "litellm"
    assert svc.config.text.model == "alias-1"


def test_independent_text_vision_embedding_providers(tmp_path, monkeypatch):
    for k in ("LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY", "LLM_VISION_PROVIDER", "LLM_VISION_MODEL", "LLM_VISION_API_KEY", "EMBEDDING_PROVIDER", "EMBEDDING_MODEL", "EMBEDDING_API_KEY"):
        monkeypatch.delenv(k, raising=False)

    env_e = _write_env(
        tmp_path,
        "LLM_PROVIDER=openai\nLLM_MODEL=gpt-4o\nLLM_API_KEY=sk-oai-12345678\n"
        "LLM_VISION_PROVIDER=anthropic\nLLM_VISION_MODEL=claude-3-7-sonnet\nLLM_VISION_API_KEY=sk-ant-87654321\n"
        "EMBEDDING_PROVIDER=ollama\nEMBEDDING_MODEL=nomic-embed-text\n",
    )
    svc = AIService(AIConfig.from_env(env_e, override=True))
    assert svc.config.text.provider == "openai"
    assert svc.config.vision.provider == "anthropic"
    assert svc.config.embedding.provider == "ollama"


def test_invalid_provider_and_missing_key_no_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    env_bad = _write_env(tmp_path, "LLM_PROVIDER=unknown_provider\nLLM_MODEL=m1\n")
    svc = AIService(AIConfig.from_env(env_bad, override=True))
    with pytest.raises(ConfigurationError):
        svc.generate(AIRequest(messages=[AIMessage(role="user", content="hi")]))

    env_nokey = _write_env(tmp_path, "LLM_PROVIDER=openai\nLLM_MODEL=gpt-4o\nLLM_API_KEY=\n")
    svc.reload(env_nokey)
    with pytest.raises(ConfigurationError):
        svc.generate(AIRequest(messages=[AIMessage(role="user", content="hi")]))


def test_secret_redaction(tmp_path):
    assert redact_secret("sk-proj-1234567890abcdef") == "sk-...cdef"
    assert redact_secret("") == "<not set>"
    env = _write_env(tmp_path, "LLM_PROVIDER=openai\nLLM_MODEL=gpt-4o\nLLM_API_KEY=sk-secret-987654321\n")
    svc = AIService(AIConfig.from_env(env, override=True))
    status = svc.get_status()
    assert "sk-secret-987654321" not in json.dumps(status)


def test_unsupported_capability_anthropic_embeddings(tmp_path):
    env = _write_env(tmp_path, "EMBEDDING_PROVIDER=anthropic\nEMBEDDING_MODEL=claude-3-7-sonnet\nEMBEDDING_API_KEY=sk-ant-12345678\n")
    svc = AIService(AIConfig.from_env(env, override=True))
    with pytest.raises(CapabilityError):
        svc.embed(EmbeddingRequest(texts=["hello"]))


def test_openai_generate_tool_call_and_json(tmp_path):
    env = _write_env(tmp_path, "LLM_PROVIDER=openai\nLLM_MODEL=gpt-4o\nLLM_API_KEY=sk-test-12345678\n")
    svc = AIService(AIConfig.from_env(env, override=True))

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "id": "chatcmpl-1",
        "model": "gpt-4o",
        "choices": [{
            "finish_reason": "tool_calls",
            "message": {
                "content": '{"ok": true}',
                "tool_calls": [{"id": "tc1", "function": {"name": "get_net", "arguments": '{"net":"GND"}'}}],
            },
        }],
        "usage": {"total_tokens": 42},
    }
    with patch("httpx.Client.post", return_value=mock_resp):
        resp = svc.generate(
            AIRequest(
                messages=[AIMessage(role="user", content="check GND")],
                response_format="json",
                tools=[AITool(name="get_net", description="d", parameters={"type": "object"})],
            )
        )
    assert resp.provider == "openai"
    assert resp.tool_calls[0].name == "get_net"
    assert resp.tool_calls[0].arguments == {"net": "GND"}


def test_retry_on_500_then_success(tmp_path):
    env = _write_env(tmp_path, "LLM_PROVIDER=ollama\nLLM_MODEL=qwen3:8b\nAI_MAX_RETRIES=1\n")
    svc = AIService(AIConfig.from_env(env, override=True))
    r500 = MagicMock(status_code=500, text="server error")
    r200 = MagicMock(status_code=200)
    r200.json.return_value = {"model": "qwen3:8b", "message": {"content": "ok"}}
    with patch("httpx.Client.post", side_effect=[r500, r200]):
        resp = svc.generate(AIRequest(messages=[AIMessage(role="user", content="hi")]))
    assert resp.content == "ok"


def test_embedding_compatibility_check(tmp_path):
    env = _write_env(tmp_path, "EMBEDDING_PROVIDER=openai\nEMBEDDING_MODEL=text-embedding-3-small\nEMBEDDING_API_KEY=sk-12345678\n")
    svc = AIService(AIConfig.from_env(env, override=True))
    ok = svc.check_embedding_compatibility({"provider": "openai", "model": "text-embedding-3-small", "dimensions": 1536})
    assert ok["compatible"] is True
    bad = svc.check_embedding_compatibility({"provider": "ollama", "model": "nomic-embed-text", "dimensions": 768})
    assert bad["compatible"] is False
    assert bad["requires_reembedding"] is True


def test_claude_reuses_anthropic_api_key_and_local_minilm_embeddings(tmp_path, monkeypatch):
    for k in ("LLM_API_KEY", "LLM_VISION_API_KEY", "EMBEDDING_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    env_p = _write_env(
        tmp_path,
        "LLM_PROVIDER=anthropic\nLLM_MODEL=claude-3-7-sonnet\n"
        "LLM_VISION_PROVIDER=anthropic\nLLM_VISION_MODEL=claude-3-7-sonnet\n"
        "ANTHROPIC_API_KEY=sk-ant-shared-key\n"
        "EMBEDDING_PROVIDER=minilm\nEMBEDDING_MODEL=all-MiniLM-L6-v2\n",
    )
    svc = AIService(AIConfig.from_env(env_p, override=True))
    assert svc.config.text.api_key == "sk-ant-shared-key"
    assert svc.config.vision.api_key == "sk-ant-shared-key"
    assert svc.config.embedding.provider == "minilm"
    assert svc.config.embedding.model == "all-MiniLM-L6-v2"
