import json

import httpx
import pytest

from app import probe
from app.capabilities import Capability, ModelConfig, ModelUnavailableError, ProviderKind
from app.openai_compat import OpenAICompatAdapter


def _adapter(handler, capability=Capability.LLM):
    cfg = ModelConfig(
        capability=capability,
        kind=ProviderKind.CLOUD,
        base_url="https://api.example.com/v1",
        model="m1",
        api_key="k",
    )
    return OpenAICompatAdapter(cfg, http=httpx.Client(transport=httpx.MockTransport(handler)))


def _full_handler(request):
    body = json.loads(request.content) if request.content else {}
    path = request.url.path
    if path.endswith("/chat/completions"):
        if body.get("stream"):
            return httpx.Response(
                200,
                text='data: {"choices":[{"delta":{"content":"好"}}]}\n\ndata: [DONE]\n\n',
            )
        if body.get("tools"):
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
        if body.get("response_format"):
            return httpx.Response(
                200, json={"choices": [{"message": {"content": '{"ok": true}'}}]}
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": "pong"}}]})
    if path.endswith("/embeddings"):
        return httpx.Response(
            200, json={"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]}
        )
    if path.endswith("/models"):
        return httpx.Response(200, json={"data": [{"id": "m1"}]})
    return httpx.Response(404)


def test_probe_llm_full_capabilities():
    profile = probe.probe(Capability.LLM, _adapter(_full_handler))
    assert profile.supports_stream is True
    assert profile.supports_json is True
    assert profile.supports_tools is True
    assert profile.checked_at is not None


def test_probe_llm_degrades_when_json_and_tools_unsupported():
    def handler(request):
        body = json.loads(request.content)
        if body.get("response_format") or body.get("tools"):
            return httpx.Response(400, text="unsupported")
        if body.get("stream"):
            return httpx.Response(400, text="no stream")
        return httpx.Response(200, json={"choices": [{"message": {"content": "pong"}}]})

    profile = probe.probe(Capability.LLM, _adapter(handler))
    assert profile.supports_json is False
    assert profile.supports_tools is False
    assert profile.supports_stream is False


def test_probe_llm_unreachable_raises():
    def handler(request):
        return httpx.Response(401, text="bad key")

    with pytest.raises(ModelUnavailableError):
        probe.probe(Capability.LLM, _adapter(handler))


def test_probe_embedding_dim():
    profile = probe.probe(Capability.EMBEDDING, _adapter(_full_handler, Capability.EMBEDDING))
    assert profile.embedding_dim == 3


def test_probe_reachable_for_asr_and_tts():
    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "m1"}]})
        return httpx.Response(404)

    profile = probe.probe(Capability.ASR, _adapter(handler, Capability.ASR))
    assert profile.raw["reachable"] is True


def test_probe_reachable_reports_false_on_error():
    def handler(request):
        return httpx.Response(500, text="boom")

    profile = probe.probe(Capability.TTS, _adapter(handler, Capability.TTS))
    assert profile.raw["reachable"] is False
