import json

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from app.capabilities import Capability, ModelConfig, ModelError, ModelUnavailableError, ProviderKind
from app.openai_compat import OpenAICompatAdapter


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: bool = True


def make_adapter(handler, capability=Capability.LLM):
    cfg = ModelConfig(
        capability=capability,
        kind=ProviderKind.CLOUD,
        base_url="https://api.example.com/v1",
        model="m1",
        api_key="k",
    )
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatAdapter(cfg, http=http)


def test_chat_text_and_auth_header():
    def handler(request):
        assert str(request.url) == "https://api.example.com/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer k"
        body = json.loads(request.content)
        assert body["model"] == "m1"
        return httpx.Response(
            200,
            json={
                "model": "m1",
                "choices": [{"message": {"role": "assistant", "content": "你好"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2},
            },
        )

    res = make_adapter(handler).chat([{"role": "user", "content": "hi"}])

    assert res.text == "你好"
    assert res.tokens_in == 3 and res.tokens_out == 2


def test_chat_structured_output_valid():
    def handler(request):
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"ok": true}'}}]}
        )

    res = make_adapter(handler).chat(
        [{"role": "user", "content": "x"}], json_schema=Answer
    )

    assert json.loads(res.text) == {"ok": True}


def test_chat_structured_output_invalid_raises():
    def handler(request):
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"nope": 1}'}}]}
        )

    with pytest.raises(ModelError):
        make_adapter(handler).chat(
            [{"role": "user", "content": "x"}], json_schema=Answer
        )


def test_chat_passes_tools_and_returns_tool_calls():
    def handler(request):
        body = json.loads(request.content)
        assert body["tools"][0]["function"]["name"] == "ping"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "1",
                                    "type": "function",
                                    "function": {"name": "ping", "arguments": "{}"},
                                }
                            ],
                        }
                    }
                ]
            },
        )

    tools = [{"type": "function", "function": {"name": "ping", "parameters": {}}}]
    res = make_adapter(handler).chat(
        [{"role": "user", "content": "x"}], tools=tools
    )

    assert res.tool_calls[0]["function"]["name"] == "ping"


def test_stream_chat_yields_pieces():
    def handler(request):
        body = json.loads(request.content)
        assert body["stream"] is True
        return httpx.Response(
            200,
            text=(
                'data: {"choices":[{"delta":{"content":"你"}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"好"}}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    pieces = list(make_adapter(handler).stream_chat([{"role": "user", "content": "hi"}]))

    assert "".join(pieces) == "你好"


def test_embed_returns_vectors_and_dim():
    def handler(request):
        assert str(request.url).endswith("/v1/embeddings")
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.3, 0.4]},
                    {"index": 0, "embedding": [0.1, 0.2]},
                ]
            },
        )

    res = make_adapter(handler, capability=Capability.EMBEDDING).embed(["a", "b"])

    assert res.dim == 2
    assert res.vectors[0] == [0.1, 0.2]


def test_transcribe_returns_segments():
    def handler(request):
        assert str(request.url).endswith("/v1/audio/transcriptions")
        return httpx.Response(
            200,
            json={
                "text": "你好世界",
                "segments": [
                    {"start": 0.0, "end": 1.2, "text": "你好"},
                    {"start": 1.2, "end": 2.5, "text": "世界"},
                ],
            },
        )

    res = make_adapter(handler, capability=Capability.ASR).transcribe(b"audio", "a.wav")

    assert [s.text for s in res.segments] == ["你好", "世界"]
    assert res.segments[1].start == 1.2


def test_synthesize_and_ocr():
    def handler(request):
        path = request.url.path
        if path.endswith("/audio/speech"):
            return httpx.Response(200, content=b"RIFF", headers={"content-type": "audio/wav"})
        if path.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "识别文字"}}]})
        return httpx.Response(404)

    tts = make_adapter(handler, capability=Capability.TTS).synthesize("你好")
    assert tts.audio == b"RIFF" and tts.content_type == "audio/wav"

    ocr = make_adapter(handler, capability=Capability.OCR).ocr_image(b"png-bytes")
    assert ocr.text == "识别文字"


def test_http_error_raises_unavailable():
    def handler(request):
        return httpx.Response(500, text="boom")

    with pytest.raises(ModelUnavailableError):
        make_adapter(handler).chat([{"role": "user", "content": "x"}])


def test_missing_base_url_raises_model_error():
    cfg = ModelConfig(Capability.LLM, ProviderKind.CLOUD, model="m")
    with pytest.raises(ModelError):
        OpenAICompatAdapter(cfg)


def test_stream_speech_yields_sse_lines():
    def handler(request):
        assert str(request.url) == "https://api.example.com/v1/audio/speech/stream"
        body = json.loads(request.content)
        assert body["input"] == "你好"
        assert body["voice"] == "alloy"
        return httpx.Response(
            200,
            text='data: {"pcm": "AAAA"}\n\ndata: [DONE]\n\n',
            headers={"content-type": "text/event-stream"},
        )

    lines = list(make_adapter(handler, capability=Capability.TTS).stream_speech("你好"))

    assert any('"pcm"' in line for line in lines)
    assert any("[DONE]" in line for line in lines)


def test_stream_speech_http_error_raises():
    def handler(request):
        return httpx.Response(500, text="boom")

    with pytest.raises(ModelUnavailableError):
        list(make_adapter(handler, capability=Capability.TTS).stream_speech("x"))


def test_chat_json_mode_sets_response_format():
    def handler(request):
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    res = make_adapter(handler).chat([{"role": "user", "content": "x"}], json_mode=True)
    assert res.text == '{"ok": true}'
