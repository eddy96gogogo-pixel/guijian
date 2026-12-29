from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from . import db
from .realtime.providers import BatchWhisperProvider, build_provider
from .realtime.settings import (
    get_realtime_settings,
    public_settings,
    set_realtime_settings,
)
from .realtime.vad import ServerVad

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


class RealtimeSettingsRequest(BaseModel):
    provider: str | None = None
    transport: str | None = None
    cloud_endpoint: str | None = None
    cloud_model: str | None = None
    cloud_api_key: str | None = None
    self_hosted_endpoint: str | None = None


@router.get("/realtime/settings")
def get_settings(request: Request):
    conn = _conn(request)
    try:
        settings = get_realtime_settings(conn)
        out = public_settings(settings)
        out["asr_ready"] = getattr(request.app.state, "asr_fn", None) is not None
        try:
            import aiortc  # noqa: F401

            out["webrtc_available"] = True
        except Exception:  # noqa: BLE001
            out["webrtc_available"] = False
        return out
    finally:
        conn.close()


@router.put("/realtime/settings")
def put_settings(request: Request, body: RealtimeSettingsRequest):
    if body.provider is not None and body.provider not in {"batch", "self_hosted", "cloud"}:
        raise HTTPException(status_code=400, detail="invalid provider")
    if body.transport is not None and body.transport not in {"ws", "webrtc"}:
        raise HTTPException(status_code=400, detail="invalid transport")
    conn = _conn(request)
    try:
        settings = set_realtime_settings(
            conn,
            provider=body.provider,
            transport=body.transport,
            cloud_endpoint=body.cloud_endpoint,
            cloud_model=body.cloud_model,
            cloud_api_key=body.cloud_api_key,
            self_hosted_endpoint=body.self_hosted_endpoint,
        )
        return public_settings(settings)
    finally:
        conn.close()


def frame_to_pcm16k(frame: Any) -> bytes:
    """aiortc/av 音频帧 → 16k 单声道 s16le PCM。

    注意：Opus 解码后的帧通常是 stereo layout，to_ndarray() 返回的形状是
    (1, samples * channels) 的交错数据，需要先按通道去交错再重采样。
    """
    import numpy as np

    arr = frame.to_ndarray()
    fmt = getattr(getattr(frame, "format", None), "name", "s16")
    if fmt == "flt":
        arr = (np.clip(arr, -1.0, 1.0) * 32767).astype(np.int16)
    elif fmt == "s32":
        arr = (arr >> 16).astype(np.int16)
    else:
        arr = arr.astype(np.int16)

    layout = getattr(frame, "layout", None)
    channels = len(layout.channels) if layout is not None and hasattr(layout, "channels") else 1
    arr = arr.reshape(-1)
    if channels > 1:
        n = (arr.size // channels) * channels
        arr = arr[:n].reshape(-1, channels).mean(axis=1).astype(np.int16)

    src_rate = int(getattr(frame, "sample_rate", 48000) or 48000)
    if src_rate != 16000 and arr.size > 0:
        n_out = max(1, int(arr.size * 16000 / src_rate))
        x_old = np.linspace(0, arr.size - 1, arr.size)
        x_new = np.linspace(0, arr.size - 1, n_out)
        arr = np.interp(x_new, x_old, arr.astype(np.float32)).astype(np.int16)
    return arr.astype("<i2").tobytes()


@router.websocket("/realtime/webrtc")
async def webrtc_voice(websocket: WebSocket):
    """WebRTC 语音传输（方案 B）：信令 + 控制事件走 WebSocket，音频走 WebRTC。

    客户端 → 服务端：
      {"type": "offer", "sdp": "..."}     一次性 SDP（含 ICE 候选）
      {"type": "cancel"}                   打断当前识别
    服务端 → 客户端：
      {"type": "answer", "sdp": "..."}
      {"type": "vad.speech_start"}         检测到说话（触发打断）
      {"type": "asr.partial", "text": "..."}
      {"type": "asr.final", "text": "...", "segments": [...]}
      {"type": "error", "message": "..."}
    """
    await websocket.accept()
    try:
        from aiortc import RTCPeerConnection, RTCSessionDescription
    except Exception as exc:  # noqa: BLE001
        await websocket.send_json({"type": "error", "message": f"webrtc unavailable: {exc}"})
        await websocket.close()
        return

    pc = RTCPeerConnection()
    send_lock = asyncio.Lock()
    state: dict[str, Any] = {"pump": None, "provider": None}

    async def send(payload: dict) -> None:
        async with send_lock:
            try:
                await websocket.send_json(payload)
            except Exception:  # noqa: BLE001
                pass

    async def send_partial(text: str) -> None:
        await send({"type": "asr.partial", "text": text})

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

    async def pump(track) -> None:
        vad = ServerVad()
        provider = None
        try:
            while True:
                try:
                    frame = await track.recv()
                except Exception:  # noqa: BLE001
                    break
                try:
                    pcm = frame_to_pcm16k(frame)
                except Exception:  # noqa: BLE001
                    continue
                if not pcm:
                    continue
                events = vad.feed(pcm)
                for kind, _payload in events:
                    if kind == "speech_start":
                        await send({"type": "vad.speech_start"})
                        if provider is not None:
                            try:
                                await provider.cancel()
                            except Exception:  # noqa: BLE001
                                pass
                            provider = None
                        try:
                            provider = await make_provider()
                        except Exception as exc:  # noqa: BLE001
                            await send({"type": "error", "message": str(exc)})
                            provider = None
                    elif kind == "speech_barge_in":
                        await send({"type": "vad.barge_in"})
                    elif kind == "utterance_end":
                        if provider is None:
                            continue
                        try:
                            result = await provider.finish()
                        except Exception as exc:  # noqa: BLE001
                            await send({"type": "error", "message": str(exc)})
                            provider = None
                            continue
                        await send(
                            {
                                "type": "asr.final",
                                "text": (result.text or "").strip(),
                                "segments": [
                                    {"start": s.start, "end": s.end, "text": s.text}
                                    for s in result.segments
                                ],
                            }
                        )
                        provider = None
                if provider is not None:
                    try:
                        await provider.feed(pcm)
                    except Exception:  # noqa: BLE001
                        pass
                    state["provider"] = provider
        except asyncio.CancelledError:
            pass
        finally:
            if provider is not None:
                try:
                    await provider.cancel()
                except Exception:  # noqa: BLE001
                    pass
            state["provider"] = None

    @pc.on("track")
    def on_track(track):
        if track.kind == "audio":
            state["pump"] = asyncio.create_task(pump(track))

    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            text = message.get("text")
            if not text:
                continue
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                continue
            kind = data.get("type")
            if kind == "offer" and data.get("sdp"):
                await pc.setRemoteDescription(RTCSessionDescription(sdp=data["sdp"], type="offer"))
                answer = await pc.createAnswer()
                await pc.setLocalDescription(answer)
                await send({"type": "answer", "sdp": pc.localDescription.sdp})
            elif kind == "cancel":
                provider = state.get("provider")
                if provider is not None:
                    try:
                        await provider.cancel()
                    except Exception:  # noqa: BLE001
                        pass
                    state["provider"] = None
    except WebSocketDisconnect:
        pass
    finally:
        task = state.get("pump")
        if task is not None:
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001
                pass
        try:
            await pc.close()
        except Exception:  # noqa: BLE001
            pass
