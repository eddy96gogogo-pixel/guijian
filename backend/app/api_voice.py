from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from . import audio_store, db, hot_words, model_store, tts, voice_notes
from .capabilities import Capability, ProviderKind
from .openai_compat import OpenAICompatAdapter
from .realtime.providers import BatchWhisperProvider, build_provider

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


class TTSRequest(BaseModel):
    text: str
    voice: str | None = None


class HotWordRequest(BaseModel):
    word: str


@router.post("/voice/upload")
async def upload_voice(
    request: Request,
    file: UploadFile = File(...),
    transcode: bool = Form(False),
):
    asr_fn = getattr(request.app.state, "asr_fn", None)
    if asr_fn is None:
        raise HTTPException(status_code=503, detail="asr not configured")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty audio file")

    cfg = request.app.state.settings
    filename = file.filename or "audio.bin"
    duration = 0.0
    if transcode:
        src = audio_store.save_audio_bytes(cfg.data_dir, data, Path(filename).suffix or ".bin")
        dst = src.with_suffix(".wav")
        try:
            audio_store.transcode_to_wav(src, dst)
        except audio_store.AudioToolError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        data = dst.read_bytes()
        filename = dst.name
        duration = audio_store.wav_duration_seconds(dst)
    elif filename.lower().endswith(".wav"):
        duration = audio_store.wav_duration_bytes(data)

    conn = _conn(request)
    try:
        result = asr_fn(data, filename)
        note = voice_notes.create_voice_note(
            conn,
            cfg.data_dir,
            audio_bytes=data,
            filename=filename,
            result=result,
            duration_s=duration,
        )
        return {
            "note_id": note.note_id,
            "audio_id": note.audio_id,
            "duration_s": note.duration_s,
            "segment_count": note.segment_count,
        }
    finally:
        conn.close()


@router.post("/asr/transcribe")
async def transcribe_only(request: Request, file: UploadFile = File(...)):
    """只做语音转文字，不生成笔记（用于对话里的语音输入）。"""
    asr_fn = getattr(request.app.state, "asr_fn", None)
    if asr_fn is None:
        raise HTTPException(status_code=503, detail="asr not configured")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty audio file")
    try:
        result = asr_fn(data, file.filename or "audio.webm")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"asr failed: {exc}") from exc
    return {
        "text": result.text,
        "segments": [
            {"start": s.start, "end": s.end, "text": s.text} for s in result.segments
        ],
    }


@router.websocket("/asr/stream")
async def asr_stream(websocket: WebSocket):
    """流式 ASR（WebSocket，方案 A）：边说话边返回 partial，说完返回 final。

    客户端 → 服务端：
      文本帧 {"type": "utterance_start"}  开始一段话
      二进制帧                              16kHz 单声道 int16 PCM
      文本帧 {"type": "utterance_end"}    结束一段话，返回 final
    服务端 → 客户端：
      {"type": "partial", "text": "..."}
      {"type": "final", "text": "...", "segments": [{"start": 0.0, "end": 1.2, "text": "..."}]}
      {"type": "error", "message": "..."}

    实际转写由 realtime/provider 决定：batch（整句兜底）/ self_hosted（自部署流式）/ cloud（云实时）。
    """
    await websocket.accept()
    if build_provider(websocket.app.state) is None:
        await websocket.send_json({"type": "error", "message": "asr not configured"})
        await websocket.close()
        return
    send_lock = asyncio.Lock()

    async def send(payload: dict) -> None:
        async with send_lock:
            try:
                await websocket.send_json(payload)
            except Exception:  # noqa: BLE001
                pass

    async def send_partial(text: str) -> None:
        await send({"type": "partial", "text": text})

    state: dict[str, object] = {"provider": None}

    async def make_provider():
        provider = build_provider(websocket.app.state, on_partial=send_partial)
        if provider is None:
            raise RuntimeError("asr not configured")
        try:
            await provider.start()
            return provider
        except Exception:  # noqa: BLE001
            asr_fn = getattr(websocket.app.state, "asr_fn", None)
            if asr_fn is not None and provider.name != "batch":
                fb = BatchWhisperProvider(asr_fn, on_partial=send_partial)
                await fb.start()
                return fb
            raise

    async def cancel_current() -> None:
        provider = state.get("provider")
        state["provider"] = None
        if provider is not None:
            try:
                await provider.cancel()
            except Exception:  # noqa: BLE001
                pass

    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            chunk = message.get("bytes")
            text = message.get("text")
            if chunk:
                provider = state.get("provider")
                if provider is None:
                    try:
                        provider = await make_provider()
                        state["provider"] = provider
                    except Exception as exc:  # noqa: BLE001
                        await send({"type": "error", "message": str(exc)})
                        continue
                try:
                    await provider.feed(chunk)
                except Exception as exc:  # noqa: BLE001
                    await send({"type": "error", "message": str(exc)})
                continue
            if not text:
                continue
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                continue
            kind = data.get("type")
            if kind == "utterance_start":
                await cancel_current()
                try:
                    state["provider"] = await make_provider()
                except Exception as exc:  # noqa: BLE001
                    await send({"type": "error", "message": str(exc)})
            elif kind == "utterance_end":
                provider = state.get("provider")
                state["provider"] = None
                if provider is None:
                    await send({"type": "final", "text": "", "segments": []})
                    continue
                try:
                    result = await provider.finish()
                except Exception as exc:  # noqa: BLE001
                    await send({"type": "error", "message": str(exc)})
                    continue
                await send(
                    {
                        "type": "final",
                        "text": (result.text or "").strip(),
                        "segments": [
                            {"start": s.start, "end": s.end, "text": s.text}
                            for s in result.segments
                        ],
                    }
                )
    except WebSocketDisconnect:
        pass
    finally:
        await cancel_current()


@router.get("/notes/{note_id}/transcript")
def get_transcript(request: Request, note_id: int):
    conn = _conn(request)
    try:
        segments = voice_notes.get_transcript(conn, note_id)
        if segments is None:
            raise HTTPException(status_code=404, detail="not a voice note")
        asset = voice_notes.get_audio_asset(conn, note_id)
        return {
            "note_id": note_id,
            "segments": segments,
            "has_audio": bool(asset and asset["file_path"] and Path(asset["file_path"]).exists()),
        }
    finally:
        conn.close()


@router.get("/notes/{note_id}/audio")
def get_audio(request: Request, note_id: int):
    conn = _conn(request)
    try:
        asset = voice_notes.get_audio_asset(conn, note_id)
        if asset is None or not asset["file_path"] or not Path(asset["file_path"]).exists():
            raise HTTPException(status_code=404, detail="audio not found")
        return FileResponse(asset["file_path"], media_type=asset.get("mime") or "audio/wav")
    finally:
        conn.close()


@router.post("/tts")
def synthesize(request: Request, body: TTSRequest):
    tts_fn = getattr(request.app.state, "tts_fn", None)
    if tts_fn is None:
        raise HTTPException(status_code=503, detail="tts not configured")
    cfg = request.app.state.settings
    conn = _conn(request)
    try:
        path = tts.synthesize(conn, cfg.data_dir, body.text, voice=body.voice, tts_fn=tts_fn)
        return {"path": str(path), "url": f"/api/tts/{path.name}", "text": body.text}
    finally:
        conn.close()


@router.post("/tts/stream")
def synthesize_stream(request: Request, body: TTSRequest):
    """流式 TTS：透传上游 SSE（data: {"pcm": base64} … [DONE]），前端用 AudioContext 边收边播。"""
    conn = _conn(request)
    try:
        cfg = model_store.get_model_config(conn, Capability.TTS)
    finally:
        conn.close()
    if cfg is None or cfg.kind not in {ProviderKind.OPENAI_COMPAT, ProviderKind.CLOUD}:
        raise HTTPException(status_code=503, detail="tts not configured")
    adapter = OpenAICompatAdapter(cfg)

    def event_stream():
        for line in adapter.stream_speech(body.text, voice=body.voice):
            if line.startswith("data:"):
                yield f"{line}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/tts/{name}")
def get_tts_file(request: Request, name: str):
    path = request.app.state.settings.data_dir / "tts" / Path(name).name
    if not path.exists():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path, media_type="audio/wav")


@router.get("/hot-words")
def list_hot_words(request: Request):
    conn = _conn(request)
    try:
        return hot_words.list_hot_words(conn)
    finally:
        conn.close()


@router.post("/hot-words")
def add_hot_word(request: Request, body: HotWordRequest):
    conn = _conn(request)
    try:
        added = hot_words.add_hot_word(conn, body.word)
        return {"added": added, "words": hot_words.list_hot_words(conn)}
    finally:
        conn.close()


@router.delete("/hot-words/{word}")
def remove_hot_word(request: Request, word: str):
    conn = _conn(request)
    try:
        removed = hot_words.remove_hot_word(conn, word)
        return {"removed": removed, "words": hot_words.list_hot_words(conn)}
    finally:
        conn.close()
