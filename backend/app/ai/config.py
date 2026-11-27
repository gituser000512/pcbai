"""Centralized .env-driven AI configuration."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv


def redact_secret(secret: Optional[str]) -> str:
    """Redact API keys/secrets for safe logging and diagnostics."""
    if not secret:
        return "<not set>"
    if len(secret) <= 8:
        return "***"
    return f"{secret[:3]}...{secret[-4:]}"


def _parse_bool(val: Optional[str], default: bool = True) -> bool:
    if val is None or val == "":
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class TaskProviderConfig:
    provider: str
    model: str
    api_key: str
    base_url: str


@dataclass
class AIConfig:
    ai_enabled: bool
    text: TaskProviderConfig
    vision: TaskProviderConfig
    embedding: TaskProviderConfig
    ollama_base_url: str
    litellm_base_url: str
    litellm_api_key: str
    request_timeout: float
    max_retries: int
    temperature: float

    @classmethod
    def from_env(cls, env_path: Optional[str | Path] = None, override: bool = True) -> "AIConfig":
        """Load configuration from .env file and environment variables."""
        if env_path is not None:
            load_dotenv(dotenv_path=Path(env_path), override=override)
        else:
            # Search backend/.env, cwd .env, and project-root .env
            repo_root_env = Path(__file__).resolve().parents[3] / ".env"
            for candidate in (Path("backend/.env"), Path(".env"), repo_root_env):
                if candidate.is_file():
                    load_dotenv(dotenv_path=candidate, override=override)
                    break

        ollama_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        litellm_url = os.getenv("LITELLM_BASE_URL", "http://localhost:4000").rstrip("/")
        litellm_key = os.getenv("LITELLM_API_KEY", "")

        def _resolve_base_url(provider: str, explicit_url: str) -> str:
            if explicit_url:
                return explicit_url.rstrip("/")
            if provider == "ollama":
                return ollama_url
            if provider == "litellm":
                return litellm_url
            if provider == "openai":
                return "https://api.openai.com/v1"
            if provider == "anthropic":
                return "https://api.anthropic.com"
            return ""

        def _resolve_api_key(provider: str, explicit_key: str) -> str:
            if explicit_key:
                return explicit_key
            if provider == "litellm":
                return litellm_key
            if provider == "anthropic":
                return os.getenv("ANTHROPIC_API_KEY", "").strip()
            if provider == "openai":
                return os.getenv("OPENAI_API_KEY", "").strip()
            return ""

        text_provider = os.getenv("LLM_PROVIDER", "openai").strip().lower()
        text_model = os.getenv("LLM_MODEL", "").strip()
        text_key = _resolve_api_key(text_provider, os.getenv("LLM_API_KEY", "").strip())
        text_url = _resolve_base_url(text_provider, os.getenv("LLM_BASE_URL", "").strip())

        vis_provider = os.getenv("LLM_VISION_PROVIDER", "").strip().lower() or text_provider
        vis_model = os.getenv("LLM_VISION_MODEL", "").strip() or text_model
        vis_key_raw = os.getenv("LLM_VISION_API_KEY", "").strip()
        if not vis_key_raw and vis_provider == text_provider:
            vis_key_raw = text_key
        vis_key = _resolve_api_key(vis_provider, vis_key_raw)
        vis_url = _resolve_base_url(vis_provider, os.getenv("LLM_VISION_BASE_URL", "").strip())

        emb_provider = os.getenv("EMBEDDING_PROVIDER", "").strip().lower() or text_provider
        emb_model = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small").strip()
        emb_key_raw = os.getenv("EMBEDDING_API_KEY", "").strip()
        if not emb_key_raw and emb_provider == text_provider:
            emb_key_raw = text_key
        emb_key = _resolve_api_key(emb_provider, emb_key_raw)
        emb_url = _resolve_base_url(emb_provider, os.getenv("EMBEDDING_BASE_URL", "").strip())

        return cls(
            ai_enabled=_parse_bool(os.getenv("AI_ENABLED"), default=True),
            text=TaskProviderConfig(text_provider, text_model, text_key, text_url),
            vision=TaskProviderConfig(vis_provider, vis_model, vis_key, vis_url),
            embedding=TaskProviderConfig(emb_provider, emb_model, emb_key, emb_url),
            ollama_base_url=ollama_url,
            litellm_base_url=litellm_url,
            litellm_api_key=litellm_key,
            request_timeout=float(os.getenv("AI_REQUEST_TIMEOUT", "120")),
            max_retries=int(os.getenv("AI_MAX_RETRIES", "2")),
            temperature=float(os.getenv("AI_TEMPERATURE", "0.2")),
        )
