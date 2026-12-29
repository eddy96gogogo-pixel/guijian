from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from .capabilities import (
    ASRResult,
    ASRSegment,
    ChatResult,
    EmbeddingResult,
    ModelConfig,
    ModelError,
    ModelUnavailableError,
    OCRResult,
    TTSResult,
)


def _text_of(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


class OpenAICompatAdapter:
    """一个适配器覆盖：云厂商 API + 自部署 Ollama / vLLM / LM Studio / llama-server。"""

    def __init__(
        self,
        config: ModelConfig,
        *,
        http: httpx.Client | None = None,
        timeout: float = 120.0,
    ):
        if not config.base_url:
            raise ModelError("base_url is required")
        self.config = config
        self._http = http or httpx.Client(timeout=timeout)

    @property
    def _base(self) -> str:
        return self.config.base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._http.request(
                method, f"{self._base}{path}", headers=self._headers(), **kwargs
            )
            response.raise_for_status()
            return response
        except httpx.HTTPStatusError as exc:
            raise ModelUnavailableError(
                f"HTTP {exc.response.status_code}: {exc.response.text[:200]}"
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(str(exc)) from exc

    def list_models(self) -> list[str]:
        data = self._request("GET", "/models").json()
        return [str(item.get("id")) for item in data.get("data") or []]

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        json_schema: type[BaseModel] | None = None,
        json_mode: bool = False,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
    ) -> ChatResult:
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_schema is not None or json_mode:
            payload["response_format"] = {"type": "json_object"}
        if tools:
            payload["tools"] = tools
        data = self._request("POST", "/chat/completions", json=payload).json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        text = _text_of(message)
        if json_schema is not None:
            try:
                text = json_schema.model_validate_json(text).model_dump_json()
            except ValidationError as exc:
                raise ModelError(f"structured output invalid: {exc}") from exc
        usage = data.get("usage") or {}
        return ChatResult(
            text=text,
            tool_calls=list(message.get("tool_calls") or []),
            model=data.get("model"),
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
        )

    def stream_chat(
        self, messages: list[dict[str, Any]], *, temperature: float = 0.2
    ) -> Iterator[str]:
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        try:
            with self._http.stream(
                "POST",
                f"{self._base}/chat/completions",
                headers=self._headers(),
                json=payload,
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        yield piece
        except httpx.HTTPStatusError as exc:
            raise ModelUnavailableError(f"HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(str(exc)) from exc

    def embed(self, texts: list[str]) -> EmbeddingResult:
        data = self._request(
            "POST",
            "/embeddings",
            json={"model": self.config.model, "input": texts},
        ).json()
        items = sorted(data.get("data") or [], key=lambda item: item.get("index", 0))
        vectors = [[float(x) for x in item.get("embedding") or []] for item in items]
        return EmbeddingResult(vectors=vectors, dim=len(vectors[0]) if vectors else 0)

    def transcribe(
        self, audio: bytes, filename: str = "audio.wav", *, prompt: str | None = None
    ) -> ASRResult:
        form = {
            "model": self.config.model or "whisper-1",
            "response_format": "verbose_json",
        }
        if prompt:
            form["prompt"] = prompt
        try:
            response = self._http.post(
                f"{self._base}/audio/transcriptions",
                headers=(
                    {"Authorization": f"Bearer {self.config.api_key}"}
                    if self.config.api_key
                    else {}
                ),
                data=form,
                files={"file": (filename, audio, "application/octet-stream")},
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            raise ModelUnavailableError(f"HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(str(exc)) from exc
        segments = [
            ASRSegment(
                start=float(s.get("start", 0.0)),
                end=float(s.get("end", 0.0)),
                text=str(s.get("text", "")).strip(),
            )
            for s in data.get("segments") or []
        ]
        text = str(data.get("text") or "".join(s.text for s in segments))
        if not segments and text:
            segments = [ASRSegment(start=0.0, end=0.0, text=text)]
        return ASRResult(segments=segments, text=text)

    def synthesize(self, text: str, *, voice: str | None = None) -> TTSResult:
        payload = {
            "model": self.config.model or "tts-1",
            "input": text,
            "voice": voice or self.config.options.get("voice", "alloy"),
        }
        try:
            response = self._http.post(
                f"{self._base}/audio/speech", headers=self._headers(), json=payload
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ModelUnavailableError(f"HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(str(exc)) from exc
        return TTSResult(
            audio=response.content,
            content_type=response.headers.get("content-type", "audio/wav"),
        )

    def stream_speech(
        self, text: str, *, voice: str | None = None, speed: float | None = None
    ) -> Iterator[str]:
        """流式 TTS：POST /audio/speech/stream，透传上游 SSE（data: {"pcm": b64} / [DONE]）。"""
        payload: dict[str, Any] = {
            "model": self.config.model or "tts-1",
            "input": text,
            "voice": voice or self.config.options.get("voice", "alloy"),
        }
        if speed:
            payload["speed"] = speed
        try:
            with self._http.stream(
                "POST",
                f"{self._base}/audio/speech/stream",
                headers=self._headers(),
                json=payload,
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    yield line
        except httpx.HTTPStatusError as exc:
            raise ModelUnavailableError(f"HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(str(exc)) from exc

    def ocr_image(
        self,
        image: bytes,
        *,
        mime: str = "image/png",
        prompt: str = "提取图片中的全部文字，保持原始顺序。",
    ) -> OCRResult:
        data_uri = f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            }
        ]
        return OCRResult(text=self.chat(messages, temperature=0).text)
