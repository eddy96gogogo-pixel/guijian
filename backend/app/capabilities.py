from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Capability(str, Enum):
    ASR = "asr"
    LLM = "llm"
    EMBEDDING = "embedding"
    TTS = "tts"
    OCR = "ocr"


class ProviderKind(str, Enum):
    BUILTIN_LOCAL = "builtin_local"   # 软件内置 CPU 模型
    OPENAI_COMPAT = "openai_compat"   # 自部署（OpenAI 兼容）
    CLOUD = "cloud"                   # 云厂商 API（同样走 OpenAI 兼容协议）


class ModelError(Exception):
    """模型层统一错误基类。"""


class ModelUnavailableError(ModelError):
    """连通 / 鉴权 / 服务端错误。"""


@dataclass
class ModelConfig:
    capability: Capability
    kind: ProviderKind
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def is_local(self) -> bool:
        return self.kind == ProviderKind.BUILTIN_LOCAL


@dataclass
class ChatResult:
    text: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    model: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    dim: int


@dataclass
class ASRSegment:
    start: float
    end: float
    text: str


@dataclass
class ASRResult:
    segments: list[ASRSegment]
    text: str


@dataclass
class TTSResult:
    audio: bytes
    content_type: str = "audio/wav"


@dataclass
class OCRResult:
    text: str


@dataclass
class CapabilityProfile:
    capability: Capability
    supports_stream: bool = False
    supports_json: bool = False
    supports_tools: bool = False
    embedding_dim: int | None = None
    checked_at: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
