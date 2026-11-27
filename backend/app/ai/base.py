"""Normalized AI request, response, error, and provider base classes."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional


class AIError(Exception):
    """Base error for centralized AI service."""


class ConfigurationError(AIError):
    """Raised when provider or model configuration is missing or invalid."""


class CapabilityError(AIError):
    """Raised when a selected provider/model does not support a requested capability."""


class ProviderError(AIError):
    """Raised when an upstream AI provider returns an error or times out."""

    def __init__(self, provider: str, message: str, status_code: Optional[int] = None) -> None:
        self.provider = provider
        self.status_code = status_code
        super().__init__(f"[{provider}] {message}")


@dataclass
class AIMessage:
    role: str  # system, user, assistant, tool
    content: str
    images: List[str] = field(default_factory=list)  # base64 or URLs for vision


@dataclass
class AITool:
    name: str
    description: str
    parameters: Dict[str, Any]


@dataclass
class AIToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class AIRequest:
    messages: List[AIMessage]
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    json_schema: Optional[Dict[str, Any]] = None
    response_format: Optional[str] = None  # "json" or None
    tools: List[AITool] = field(default_factory=list)


@dataclass
class AIResponse:
    content: str
    provider: str
    model: str
    tool_calls: List[AIToolCall] = field(default_factory=list)
    usage: Dict[str, int] = field(default_factory=dict)
    raw_metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AIStreamChunk:
    delta: str
    done: bool = False
    provider: str = ""
    model: str = ""


@dataclass
class EmbeddingRequest:
    texts: List[str]


@dataclass
class EmbeddingResponse:
    vectors: List[List[float]]
    provider: str
    model: str
    dimensions: int


class BaseAIProvider(ABC):
    """Abstract base class for all AI provider adapters."""

    provider_name: str = "base"

    def __init__(
        self,
        model: str,
        api_key: str = "",
        base_url: str = "",
        timeout: float = 120.0,
        max_retries: int = 2,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries

    @abstractmethod
    def generate(self, request: AIRequest) -> AIResponse:
        ...

    @abstractmethod
    def stream(self, request: AIRequest) -> Iterator[AIStreamChunk]:
        ...

    @abstractmethod
    def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        ...

    @abstractmethod
    def health_check(self) -> Dict[str, Any]:
        """Lightweight connectivity check (distinct from full inference)."""
        ...
