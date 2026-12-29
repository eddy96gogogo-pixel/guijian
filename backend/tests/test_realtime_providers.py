import asyncio
import base64
import json

from app import db
from app.capabilities import ASRResult, ASRSegment
from app.realtime.providers import (
    BatchWhisperProvider,
    CloudRealtimeConfig,
    CloudRealtimeProvider,
    SelfHostedStreamingProvider,
    _resample_s16le,
    build_provider,
)
from app.realtime.settings import set_realtime_settings


def _pcm(ms: int, rate: int = 16000) -> bytes:
    return b"\x01\x00" * int(rate * ms / 1000)


def test_resample_s16le_ratio():
    out = _resample_s16le(_pcm(100, 16000), 16000, 24000)
    assert len(out) == 2400 * 2  # 100ms@24k = 2400 samples * 2 bytes


def test_batch_provider_partial_and_final():
    calls = {"n": 0}

    def fake_asr(wav: bytes, name: str):
        calls["n"] += 1
        return ASRResult(segments=[ASRSegment(0, 0.5, f"len={len(wav)}")], text=f"len={len(wav)}")

    partials = []

    async def run():
        provider = BatchWhisperProvider(fake_asr, on_partial=lambda t: _collect(partials, t), partial_interval=0.05)
        await provider.start()
        await provider.feed(_pcm(500))
        await asyncio.sleep(0.25)
        result = await provider.finish()
        await provider.cancel()
        return result

    async def _collect(store, text):
        store.append(text)

    result = asyncio.run(run())
    assert partials, "应至少产生一次 partial"
    assert result.text.startswith("len=")


class FakeCloudWS:
    def __init__(self):
        self.sent = []
        self.closed = False
        self.queue: asyncio.Queue = asyncio.Queue()

    async def send(self, data):
        if isinstance(data, str):
            self.sent.append(json.loads(data))
        else:
            self.sent.append(data)

    async def close(self):
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.queue.get()
        if item is None:
            raise StopAsyncIteration
        return item


def test_cloud_realtime_provider_partial_and_final():
    async def run():
        ws = FakeCloudWS()
        got = []
        cfg = CloudRealtimeConfig(endpoint="wss://example.test/v1/realtime", api_key="k", model="m")

        async def connect(url, additional_headers=None):
            got.append(("url", url, additional_headers.get("Authorization") if additional_headers else None))
            return ws

        partials = []

        async def on_partial(t):
            partials.append(t)

        provider = CloudRealtimeProvider(cfg, on_partial=on_partial, connect_fn=connect)
        await provider.start()
        assert got[0][1].endswith("intent=transcription")
        assert got[0][2] == "Bearer k"
        assert ws.sent[0]["type"] == "session.update"

        await provider.feed(_pcm(200))
        assert ws.sent[1]["type"] == "input_audio_buffer.append"
        b64 = ws.sent[1]["audio"]
        assert len(base64.b64decode(b64)) == 4800 * 2  # 200ms@24k = 4800 samples * 2 bytes

        await ws.queue.put(json.dumps({"type": "conversation.item.input_audio_transcription.delta", "delta": "你好"}))
        await asyncio.sleep(0.05)
        assert partials == ["你好"]

        await ws.queue.put(
            json.dumps({"type": "conversation.item.input_audio_transcription.completed", "transcript": "你好世界"})
        )
        result = await provider.finish()
        assert result.text == "你好世界"
        assert ws.closed is True

    asyncio.run(run())


def test_self_hosted_provider_partial_and_final():
    async def run():
        ws = FakeCloudWS()
        partials = []

        async def on_partial(t):
            partials.append(t)

        async def connect(url):
            return ws

        provider = SelfHostedStreamingProvider("ws://127.0.0.1:9999/asr", on_partial=on_partial, connect_fn=connect)
        await provider.start()
        assert ws.sent[0] == {"type": "start"}
        await provider.feed(_pcm(100))
        assert isinstance(ws.sent[1], bytes)
        await ws.queue.put(json.dumps({"type": "partial", "text": "支付"}))
        await asyncio.sleep(0.05)
        assert partials == ["支付"]
        await ws.queue.put(
            json.dumps({"type": "final", "text": "支付回调", "segments": [{"start": 0, "end": 1, "text": "支付回调"}]})
        )
        result = await provider.finish()
        assert result.text == "支付回调"
        assert result.segments[0].text == "支付回调"
        assert ws.closed is True

    asyncio.run(run())


def _conn(tmp_path):
    conn = db.connect(tmp_path / "rt.db")
    db.run_migrations(conn)
    return conn


class _State:
    def __init__(self, db_path, asr_fn=None):
        class _Cfg:
            pass

        cfg = _Cfg()
        cfg.db_path = db_path
        self.settings = cfg
        self.asr_fn = asr_fn


def test_build_provider_falls_back_to_batch(tmp_path):
    conn = _conn(tmp_path)
    set_realtime_settings(conn, provider="cloud")  # 没有 endpoint/key
    conn.close()
    state = _State(tmp_path / "rt.db", asr_fn=lambda data, name: ASRResult(segments=[], text="x"))
    provider = build_provider(state)
    assert provider.name == "batch"


def test_build_provider_cloud_requires_allow_external(tmp_path):
    conn = _conn(tmp_path)
    set_realtime_settings(
        conn, provider="cloud", cloud_endpoint="wss://example.test/v1/realtime", cloud_api_key="k"
    )
    conn.close()
    state = _State(tmp_path / "rt.db", asr_fn=lambda data, name: ASRResult(segments=[], text="x"))
    assert build_provider(state).name == "batch"

    from app import model_store

    conn = _conn(tmp_path)
    model_store.set_allow_external(conn, True)
    conn.close()
    assert build_provider(state).name == "cloud"


def test_build_provider_self_hosted(tmp_path):
    conn = _conn(tmp_path)
    set_realtime_settings(conn, provider="self_hosted", self_hosted_endpoint="ws://127.0.0.1:9999/asr")
    conn.close()
    state = _State(tmp_path / "rt.db", asr_fn=None)
    assert build_provider(state).name == "self_hosted"


def test_build_provider_none_without_anything(tmp_path):
    conn = _conn(tmp_path)
    conn.close()
    state = _State(tmp_path / "rt.db", asr_fn=None)
    assert build_provider(state) is None
