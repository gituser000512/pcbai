"""Provider and model configuration validation & health diagnostics."""
from __future__ import annotations

from typing import Any, Dict

from .base import ConfigurationError
from .capabilities import get_capabilities
from .config import AIConfig, TaskProviderConfig, redact_secret
from .factory import create_provider


def _validate_task(name: str, cfg: TaskProviderConfig, timeout: float, max_retries: int) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "task": name,
        "provider": cfg.provider,
        "model": cfg.model or "<not set>",
        "api_key": redact_secret(cfg.api_key),
        "base_url": cfg.base_url,
        "config_valid": False,
        "reachable": False,
        "capabilities": sorted(get_capabilities(cfg.provider)),
        "error": None,
    }
    try:
        provider = create_provider(cfg, timeout=timeout, max_retries=max_retries)
        info["config_valid"] = True
        hc = provider.health_check()
        info["reachable"] = bool(hc.get("reachable"))
        if not info["reachable"] and hc.get("error"):
            info["error"] = hc["error"]
    except ConfigurationError as exc:
        info["error"] = str(exc)
    return info


def validate_ai_configuration(config: AIConfig | None = None) -> Dict[str, Any]:
    cfg = config or AIConfig.from_env()
    return {
        "ai_enabled": cfg.ai_enabled,
        "text": _validate_task("text", cfg.text, cfg.request_timeout, cfg.max_retries),
        "vision": _validate_task("vision", cfg.vision, cfg.request_timeout, cfg.max_retries),
        "embedding": _validate_task("embedding", cfg.embedding, cfg.request_timeout, cfg.max_retries),
    }
