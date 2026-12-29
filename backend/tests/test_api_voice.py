import pytest

from app.capabilities import ASRResult, ASRSegment, TTSResult


@pytest.fixture
def voice_client(client):
    app = client.app
    app.state.asr_fn = lambda data, name: ASRResult(
        segments=[ASRSegment(0.0, 4.0, "支付回调重试还没验证")],
        text="支付回调重试还没验证",
    )
    app.state.tts_fn = lambda text, voice: TTSResult(audio=b"RIFF", content_type="audio/wav")
    return client


def test_upload_voice_creates_voice_note(voice_client):
    r = voice_client.post(
        "/api/voice/upload",
        files={"file": ("上线风险.wav", b"raw-audio", "audio/wav")},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["segment_count"] == 1

    transcript = voice_client.get(f"/api/notes/{body['note_id']}/transcript").json()
    assert transcript["segments"][0]["text"] == "支付回调重试还没验证"
    assert transcript["has_audio"] is True

    audio = voice_client.get(f"/api/notes/{body['note_id']}/audio")
    assert audio.status_code == 200
    assert audio.content == b"raw-audio"


def test_upload_voice_requires_asr(client):
    r = client.post(
        "/api/voice/upload",
        files={"file": ("a.wav", b"raw", "audio/wav")},
    )
    assert r.status_code == 503


def test_upload_voice_rejects_empty_audio(voice_client):
    r = voice_client.post(
        "/api/voice/upload",
        files={"file": ("a.wav", b"", "audio/wav")},
    )
    assert r.status_code == 400


def test_tts_endpoint_caches_file(voice_client):
    r1 = voice_client.post("/api/tts", json={"text": "今日简报"})
    assert r1.status_code == 200
    url = r1.json()["url"]
    r2 = voice_client.get(url)
    assert r2.status_code == 200
    assert r2.content == b"RIFF"


def test_tts_requires_tts_fn(client):
    assert client.post("/api/tts", json={"text": "x"}).status_code == 503


def test_hot_words_crud_endpoints(client):
    assert client.get("/api/hot-words").json() == []
    assert client.post("/api/hot-words", json={"word": "支付回调"}).json()["added"] is True
    assert client.get("/api/hot-words").json() == ["支付回调"]
    assert client.delete("/api/hot-words/支付回调").json()["removed"] is True
    assert client.get("/api/hot-words").json() == []


def test_transcript_404_for_missing_note(client):
    assert client.get("/api/notes/9999/transcript").status_code == 404


def test_tts_stream_requires_config(client):
    r = client.post("/api/tts/stream", json={"text": "你好"})
    assert r.status_code == 503


def test_tts_stream_passes_sse(client, monkeypatch):
    r = client.put(
        "/api/settings/models/tts",
        json={"capability": "tts", "kind": "openai_compat", "base_url": "http://127.0.0.1:1/v1", "model": "tts-local"},
    )
    assert r.status_code == 200

    class FakeAdapter:
        def __init__(self, cfg):
            self.cfg = cfg

        def stream_speech(self, text, voice=None):
            yield 'data: {"pcm": "AAAA"}'
            yield "data: [DONE]"

    monkeypatch.setattr("app.api_voice.OpenAICompatAdapter", FakeAdapter)
    r = client.post("/api/tts/stream", json={"text": "你好"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert '"pcm"' in r.text
    assert "[DONE]" in r.text


def test_asr_transcribe_only_returns_text(voice_client):
    r = voice_client.post(
        "/api/asr/transcribe",
        files={"file": ("q.webm", b"audio-bytes", "audio/webm")},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == "支付回调重试还没验证"
    assert len(body["segments"]) == 1


def test_asr_transcribe_requires_asr(client):
    r = client.post("/api/asr/transcribe", files={"file": ("q.webm", b"x", "audio/webm")})
    assert r.status_code == 503


def test_asr_stream_websocket_final(client):
    from app.capabilities import ASRResult, ASRSegment

    client.app.state.asr_fn = lambda data, name: ASRResult(
        segments=[ASRSegment(0.0, 1.2, "你好世界")], text="你好世界"
    )
    with client.websocket_connect("/api/asr/stream") as ws:
        ws.send_json({"type": "utterance_start"})
        ws.send_bytes(b"\x00\x00" * 16000)
        ws.send_json({"type": "utterance_end"})
        final = None
        for _ in range(5):
            msg = ws.receive_json()
            if msg["type"] == "final":
                final = msg
                break
        assert final is not None
        assert final["text"] == "你好世界"
        assert final["segments"][0]["text"] == "你好世界"


def test_asr_stream_utterance_start_clears_buffer(client):
    from app.capabilities import ASRResult, ASRSegment

    def fake_asr(data, name):
        # 返回 pcm 数据的长度，用来判断缓冲是否被清空
        return ASRResult(segments=[ASRSegment(0, 1, f"len={len(data)}")], text=f"len={len(data)}")

    client.app.state.asr_fn = fake_asr
    with client.websocket_connect("/api/asr/stream") as ws:
        ws.send_json({"type": "utterance_start"})
        ws.send_bytes(b"\x01\x00" * 8000)      # 第一段：0.5s
        ws.send_json({"type": "utterance_start"})  # 清空
        ws.send_bytes(b"\x02\x00" * 4000)      # 第二段：0.25s
        ws.send_json({"type": "utterance_end"})
        final = None
        for _ in range(5):
            msg = ws.receive_json()
            if msg["type"] == "final":
                final = msg
                break
        assert final is not None
        assert final["text"] == f"len={44 + 8000}"   # 只有第二段（wav 头 44 + 4000*2 字节）


def test_asr_stream_empty_utterance_returns_empty_final(client):
    from app.capabilities import ASRResult, ASRSegment

    client.app.state.asr_fn = lambda data, name: ASRResult(segments=[], text="x")
    with client.websocket_connect("/api/asr/stream") as ws:
        ws.send_json({"type": "utterance_end"})
        msg = ws.receive_json()
        assert msg == {"type": "final", "text": "", "segments": []}


def test_asr_stream_not_configured(client):
    # client fixture 默认没有 asr_fn
    with client.websocket_connect("/api/asr/stream") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"
        assert "asr" in msg["message"]
