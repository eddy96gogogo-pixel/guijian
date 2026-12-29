from __future__ import annotations

import asyncio
import base64
import json
from abc import ABC, abstractmethod
from array import array
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..audio_store import wav_from_pcm16
from ..capabilities import ASRResult, ASRSegment

PartialFn = Callable[[str], Awaitable[None]]


class StreamingAsrProvider(ABC):
    """流式 ASR Provider 接口：start / feed(pcm16) / finish / cancel，partial 通过回调上报。"""

    name = "base"

    def __init__(self, on_partial: PartialFn | None = None):
        self._on_partial = on_partial

    def set_partial_handler(self, fn: PartialFn | None) -> None:
        self._on_partial = fn

    async def _emit_partial(self, text: str) -> None:
        text = (text or "").strip()
        if text and self._on_partial is not None:
            await self._on_partial(text)

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def feed(self, pcm: bytes) -> None: ...

    @abstractmethod
    async def finish(self) -> ASRResult: ...

    @abstractmethod
    async def cancel(self) -> None: ...


class BatchWhisperProvider(StreamingAsrProvider):
    """整句转写兜底（batch）：周期性重跑当前缓冲获得近似 partial，结束时全量转写。"""

    name = "batch"

    def __init__(
        self,
        asr_fn: Callable[[bytes, str], ASRResult],
        on_partial: PartialFn | None = None,
        partial_interval: float = 0.4,
        min_audio_bytes: int = 3200,
    ):
        super().__init__(on_partial)
        self._asr_fn = asr_fn
        self._interval = partial_interval
        self._min_audio = min_audio_bytes
        self._pcm = bytearray()
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._last_len = 0

    async def start(self) -> None:
        self._pcm.clear()
        self._last_len = 0
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._partial_loop())

    async def feed(self, pcm: bytes) -> None:
        self._pcm.extend(pcm)

    async def _transcribe(self, audio: bytes) -> ASRResult:
        wav = wav_from_pcm16(audio, 16000)
        async with self._lock:
            return await asyncio.to_thread(self._asr_fn, wav, "stream.wav")

    async def _partial_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._interval)
                audio = bytes(self._pcm)
                if len(audio) < self._min_audio or len(audio) == self._last_len:
                    continue
                self._last_len = len(audio)
                try:
                    result = await self._transcribe(audio)
                except Exception:  # noqa: BLE001
                    continue
                await self._emit_partial(result.text or "")
        except asyncio.CancelledError:
            pass

    async def finish(self) -> ASRResult:
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001
                pass
        audio = bytes(self._pcm)
        self._pcm.clear()
        self._last_len = 0
        if not audio:
            return ASRResult(segments=[], text="")
        return await self._transcribe(audio)

    async def cancel(self) -> None:
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001
                pass
        self._pcm.clear()
        self._last_len = 0


@dataclass
class CloudRealtimeConfig:
    endpoint: str
    api_key: str
    model: str = "gpt-4o-transcribe"
    sample_rate: int = 24000


def _resample_s16le(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """线性插值重采样（s16le 单声道）。"""
    if src_rate == dst_rate or not pcm:
        return pcm
    src = array("h")
    src.frombytes(pcm)
    if len(src) == 0:
        return b""
    ratio = dst_rate / src_rate
    n_out = max(1, int(len(src) * ratio))
    out = array("h", [0]) * n_out
    for i in range(n_out):
        pos = i / ratio
        i0 = int(pos)
        if i0 >= len(src) - 1:
            out[i] = src[-1]
        else:
            frac = pos - i0
            out[i] = int(src[i0] + (src[i0 + 1] - src[i0]) * frac)
    return out.tobytes()


class CloudRealtimeProvider(StreamingAsrProvider):
    """云实时 ASR（方案 C）：OpenAI Realtime 转写协议（WebSocket）。

    - 连接 `{endpoint}?intent=transcription`
    - 发送 `session.update`（transcription 会话，audio/pcm @ sample_rate）
    - 音频通过 `input_audio_buffer.append`（base64 PCM16）持续上行
    - 服务端事件 `conversation.item.input_audio_transcription.delta/completed`
    """

    name = "cloud"

    def __init__(
        self,
        config: CloudRealtimeConfig,
        on_partial: PartialFn | None = None,
        connect_fn: Callable[..., Awaitable[Any]] | None = None,
        sample_rate_in: int = 16000,
    ):
        super().__init__(on_partial)
        self.config = config
        self._connect_fn = connect_fn
        self._sample_rate_in = sample_rate_in
        self._ws: Any = None
        self._reader: asyncio.Task | None = None
        self._final_event = asyncio.Event()
        self._delta_text = ""
        self._final_text = ""

    def _ws_url(self) -> str:
        url = self.config.endpoint.rstrip("/")
        if "intent=" in url:
            return url
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}intent=transcription"

    async def start(self) -> None:
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "OpenAI-Beta": "realtime=v1",
        }
        if self._connect_fn is not None:
            self._ws = await self._connect_fn(self._ws_url(), additional_headers=headers)
        else:
            from websockets.asyncio.client import connect

            self._ws = await connect(self._ws_url(), additional_headers=headers, max_size=None)
        self._delta_text = ""
        self._final_text = ""
        self._final_event.clear()
        await self._ws.send(
            json.dumps(
                {
                    "type": "session.update",
                    "session": {
                        "type": "transcription",
                        "audio": {
                            "input": {
                                "format": {
                                    "type": "audio/pcm",
                                    "rate": self.config.sample_rate,
                                }
                            }
                        },
                    },
                },
                ensure_ascii=False,
            )
        )
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        ws = self._ws
        if ws is None:
            return
        try:
            async for raw in ws:
                if isinstance(raw, bytes):
                    continue
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind = data.get("type")
                if kind == "conversation.item.input_audio_transcription.delta":
                    self._delta_text += str(data.get("delta") or "")
                    await self._emit_partial(self._delta_text)
                elif kind == "conversation.item.input_audio_transcription.completed":
                    self._final_text = str(data.get("transcript") or self._delta_text or "")
                    self._final_event.set()
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001
            pass

    async def feed(self, pcm: bytes) -> None:
        if self._ws is None or not pcm:
            return
        audio = _resample_s16le(pcm, self._sample_rate_in, self.config.sample_rate)
        await self._ws.send(
            json.dumps(
                {
                    "type": "input_audio_buffer.append",
                    "audio": base64.b64encode(audio).decode("ascii"),
                }
            )
        )

    async def finish(self) -> ASRResult:
        if self._ws is not None:
            try:
                await self._ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
            except Exception:  # noqa: BLE001
                pass
            try:
                await asyncio.wait_for(self._final_event.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass
        text = (self._final_text or self._delta_text).strip()
        await self.cancel()
        segments = [ASRSegment(0.0, 0.0, text)] if text else []
        return ASRResult(segments=segments, text=text)

    async def cancel(self) -> None:
        task = self._reader
        self._reader = None
        if task is not None:
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001
                pass
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass


class SelfHostedStreamingProvider(StreamingAsrProvider):
    """自部署流式 ASR（方案 A/B 的模型侧）：连接自建流式 ASR 网关（WebSocket）。

    约定协议（客户端 → 网关）：
      文本 {"type":"start"} / 二进制 16k s16le PCM / 文本 {"type":"end"}
    网关 → 客户端：
      {"type":"partial","text":...} / {"type":"final","text":...,"segments":[{"start":..,"end":..,"text":..}]}
    """

    name = "self_hosted"

    def __init__(
        self,
        endpoint: str,
        on_partial: PartialFn | None = None,
        connect_fn: Callable[..., Awaitable[Any]] | None = None,
    ):
        super().__init__(on_partial)
        self.endpoint = endpoint
        self._connect_fn = connect_fn
        self._ws: Any = None
        self._reader: asyncio.Task | None = None
        self._final_event = asyncio.Event()
        self._final: ASRResult | None = None
        self._delta = ""

    async def start(self) -> None:
        if self._connect_fn is not None:
            self._ws = await self._connect_fn(self.endpoint)
        else:
            from websockets.asyncio.client import connect

            self._ws = await connect(self.endpoint, max_size=None)
        self._final_event.clear()
        self._final = None
        self._delta = ""
        await self._ws.send(json.dumps({"type": "start"}))
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        ws = self._ws
        if ws is None:
            return
        try:
            async for raw in ws:
                if isinstance(raw, bytes):
                    continue
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind = data.get("type")
                if kind == "partial":
                    text = str(data.get("text") or "")
                    if text:
                        self._delta = text
                        await self._emit_partial(text)
                elif kind == "final":
                    text = str(data.get("text") or self._delta or "")
                    segs = [
                        ASRSegment(
                            start=float(s.get("start", 0.0)),
                            end=float(s.get("end", 0.0)),
                            text=str(s.get("text", "")),
                        )
                        for s in data.get("segments") or []
                    ]
                    if not segs and text:
                        segs = [ASRSegment(0.0, 0.0, text)]
                    self._final = ASRResult(segments=segs, text=text)
                    self._final_event.set()
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001
            pass

    async def feed(self, pcm: bytes) -> None:
        if self._ws is not None and pcm:
            await self._ws.send(pcm)

    async def finish(self) -> ASRResult:
        if self._ws is not None:
            try:
                await self._ws.send(json.dumps({"type": "end"}))
            except Exception:  # noqa: BLE001
                pass
            try:
                await asyncio.wait_for(self._final_event.wait(), timeout=10.0)
            except asyncio.TimeoutError:
                pass
        result = self._final or ASRResult(
            segments=[ASRSegment(0.0, 0.0, self._delta)] if self._delta else [], text=self._delta
        )
        await self.cancel()
        return result

    async def cancel(self) -> None:
        task = self._reader
        self._reader = None
        if task is not None:
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001
                pass
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass


def build_provider(app_state, *, on_partial: PartialFn | None = None) -> StreamingAsrProvider | None:
    """按设置（app_state.settings.db_path + app_state.asr_fn）构建 ASR provider。

    选择顺序：显式配置的 provider → 不可用时回退 batch（asr_fn）。
    云实时 provider 需要「允许外发」开关打开。
    """
    from .. import db, model_store
    from .settings import get_realtime_settings

    cfg = app_state.settings
    conn = db.connect(cfg.db_path)
    try:
        rt = get_realtime_settings(conn)
        allow_external = model_store.get_allow_external(conn)
    finally:
        conn.close()

    want = rt.get("provider", "batch")
    if want == "cloud" and rt.get("cloud_endpoint") and rt.get("cloud_api_key") and allow_external:
        return CloudRealtimeProvider(
            CloudRealtimeConfig(
                endpoint=rt["cloud_endpoint"],
                api_key=rt["cloud_api_key"],
                model=rt.get("cloud_model") or "gpt-4o-transcribe",
            ),
            on_partial=on_partial,
        )
    if want == "self_hosted" and rt.get("self_hosted_endpoint"):
        return SelfHostedStreamingProvider(rt["self_hosted_endpoint"], on_partial=on_partial)

    asr_fn = getattr(app_state, "asr_fn", None)
    if asr_fn is not None:
        return BatchWhisperProvider(asr_fn, on_partial=on_partial)
    return None
