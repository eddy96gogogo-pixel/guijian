"""OpenAI 兼容的 TTS 桥接服务：把本机上自定义协议的 TTS 服务 (/HttpService) 包成 /v1/audio/speech。

部署在 GPU 服务器上，端口 8802。
环境变量：
  TTS_BRIDGE_URL    默认 http://127.0.0.1:8801/HttpService
  TTS_DEFAULT_TIMBER 默认 40000
  TTS_SR            默认 24000
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import uuid
import wave
from urllib import request as urlrequest
from urllib.error import URLError

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

TTS_BRIDGE_URL = os.environ.get("TTS_BRIDGE_URL", "http://127.0.0.1:8801/HttpService")
DEFAULT_TIMBER = os.environ.get("TTS_DEFAULT_TIMBER", "40000")
SAMPLE_RATE = int(os.environ.get("TTS_SR", "24000"))
MAX_CHUNK_CHARS = 400
STREAM_MAX_CHARS = 900

app = FastAPI(title="tts-openai-proxy")


class SpeechRequest(BaseModel):
    model: str = "tts-local"
    input: str
    voice: str | None = None
    response_format: str = "wav"
    speed: float | None = None


def _split_text(text: str, limit: int = MAX_CHUNK_CHARS) -> list[str]:
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    parts = re.split(r"(?<=[。！？!?；;\n])", text)
    chunks: list[str] = []
    buf = ""
    for part in parts:
        if not part:
            continue
        if len(buf) + len(part) <= limit:
            buf += part
        else:
            if buf:
                chunks.append(buf)
            buf = part[:limit]
    if buf:
        chunks.append(buf)
    return chunks


def _synth_chunk(text: str, timber: str, speed: float | None) -> bytes:
    params = {"aue": "0", "sr": str(SAMPLE_RATE), "tim": timber, "tt": "0"}
    if speed:
        params["sp"] = str(speed)
    payload = {
        "platform": "Linux",
        "version": "0",
        "parameters": params,
    }
    headers = {
        "Service-Type": "synthesis",
        "User-Id": "shiyu",
        "Request-Id": str(uuid.uuid4()),
        "Sequence-Id": "-1",
        "Protocol": "1",
        "Property": json.dumps(payload),
        "Content-Type": "text/plain; charset=utf-8",
    }
    req = urlrequest.Request(
        TTS_BRIDGE_URL,
        data=text.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlrequest.urlopen(req, timeout=120) as resp:
            raw = resp.read()
    except (URLError, TimeoutError, OSError) as exc:
        raise HTTPException(status_code=502, detail=f"TTS 服务 request failed: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail="TTS 服务 returned non-json") from exc
    if data.get("status") != 0:
        raise HTTPException(
            status_code=502,
            detail=f"TTS 服务 error {data.get('status')}: {data.get('message')}",
        )
    audio_b64 = data.get("audio") or ""
    if not audio_b64:
        raise HTTPException(status_code=502, detail="TTS 服务 returned empty audio")
    return base64.b64decode(audio_b64)


def _merge_wavs(parts: list[bytes]) -> bytes:
    if len(parts) == 1:
        return parts[0]
    out = io.BytesIO()
    writer = None
    for part in parts:
        with wave.open(io.BytesIO(part), "rb") as reader:
            if writer is None:
                writer = wave.open(out, "wb")
                writer.setnchannels(reader.getnchannels())
                writer.setsampwidth(reader.getsampwidth())
                writer.setframerate(reader.getframerate())
            writer.writeframes(reader.readframes(reader.getnframes()))
    if writer is not None:
        writer.close()
    return out.getvalue()


def _stream_one_chunk(text: str, timber: str, speed: float | None):
    """按 TTS 流式协议（Sequence-Id 递增取包）逐包产出 PCM 字节（aue=1, 16-bit LE）。"""
    params = {"aue": "1", "sr": str(SAMPLE_RATE), "tim": timber, "tt": "0"}
    if speed:
        params["sp"] = str(speed)
    prop = json.dumps({"platform": "Linux", "version": "0", "parameters": params})
    request_id = str(uuid.uuid4())
    seq = 1
    body = text.encode("utf-8")
    while seq <= 400:
        headers = {
            "Service-Type": "synthesis",
            "User-Id": "shiyu",
            "Request-Id": request_id,
            "Sequence-Id": str(seq),
            "Protocol": "1",
            "Property": prop,
            "Content-Type": "text/plain; charset=utf-8",
        }
        req = urlrequest.Request(TTS_BRIDGE_URL, data=body, headers=headers, method="POST")
        try:
            with urlrequest.urlopen(req, timeout=120) as resp:
                raw = resp.read()
        except (URLError, TimeoutError, OSError) as exc:
            raise HTTPException(status_code=502, detail=f"TTS 服务 stream failed: {exc}") from exc
        data = json.loads(raw)
        if data.get("status") != 0:
            raise HTTPException(
                status_code=502,
                detail=f"TTS 服务 error {data.get('status')}: {data.get('message')}",
            )
        audio = data.get("audio") or ""
        if audio:
            yield base64.b64decode(audio)
        if (data.get("index") or 0) < 0 or float(data.get("progress") or 0) >= 1.0:
            break
        seq += 1
        body = b""


def _sse(obj: dict) -> bytes:
    return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")


@app.get("/health")
def health():
    return {"ok": True, "bridge_url": TTS_BRIDGE_URL, "timber": DEFAULT_TIMBER}


@app.get("/v1/models")
def models():
    return {
        "object": "list",
        "data": [{"id": "tts-local", "object": "model", "owned_by": "local"}],
    }


@app.post("/v1/audio/speech/stream")
def speech_stream(body: SpeechRequest):
    """SSE 流式合成：每个事件 {"pcm": base64(16-bit LE 24k 单声道)}，结束发 [DONE]。"""
    text = (body.input or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="input is required")
    timber = body.voice if (body.voice and body.voice.isdigit()) else DEFAULT_TIMBER
    chunks = _split_text(text, limit=STREAM_MAX_CHARS)

    def gen():
        try:
            for chunk in chunks:
                for pcm in _stream_one_chunk(chunk, timber, body.speed):
                    yield _sse({"pcm": base64.b64encode(pcm).decode("ascii")})
        except HTTPException as exc:
            yield _sse({"error": str(exc.detail)})
        except Exception as exc:  # noqa: BLE001
            yield _sse({"error": str(exc)})
        yield b"data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/v1/audio/speech")
def speech(body: SpeechRequest):
    text = (body.input or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="input is required")
    timber = body.voice if (body.voice and body.voice.isdigit()) else DEFAULT_TIMBER
    chunks = _split_text(text)
    if not chunks:
        raise HTTPException(status_code=400, detail="input is empty")
    wavs = [_synth_chunk(chunk, timber, body.speed) for chunk in chunks]
    merged = _merge_wavs(wavs)
    return Response(content=merged, media_type="audio/wav")
