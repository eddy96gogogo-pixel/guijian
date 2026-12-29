from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel

from .capabilities import Capability, CapabilityProfile, ModelError
from .openai_compat import OpenAICompatAdapter


class _Ok(BaseModel):
    ok: bool = True


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def probe_llm(adapter: OpenAICompatAdapter) -> CapabilityProfile:
    """检查：连通与鉴权、结构化 JSON、工具调用、流式输出。"""
    profile = CapabilityProfile(capability=Capability.LLM)
    adapter.chat([{"role": "user", "content": "ping"}], temperature=0)
    profile.raw["chat"] = True

    try:
        adapter.chat(
            [{"role": "user", "content": '只返回 JSON：{"ok": true}'}],
            json_schema=_Ok,
            temperature=0,
        )
        profile.supports_json = True
    except ModelError:
        pass

    try:
        result = adapter.chat(
            [{"role": "user", "content": "调用 ping 工具"}],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "ping",
                        "description": "连通性测试",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ],
            temperature=0,
        )
        profile.supports_tools = bool(result.tool_calls)
    except ModelError:
        pass

    try:
        streamed = "".join(
            adapter.stream_chat([{"role": "user", "content": "ping"}], temperature=0)
        )
        profile.supports_stream = bool(streamed)
    except ModelError:
        pass

    profile.checked_at = _now()
    return profile


def probe_embedding(adapter: OpenAICompatAdapter) -> CapabilityProfile:
    profile = CapabilityProfile(capability=Capability.EMBEDDING)
    result = adapter.embed(["ping"])
    profile.embedding_dim = result.dim
    profile.raw["embedding_dim"] = result.dim
    profile.checked_at = _now()
    return profile


def probe_reachable(capability: Capability, adapter: OpenAICompatAdapter) -> CapabilityProfile:
    """ASR / TTS / OCR：只验证连通与鉴权（拉一次 /models），失败记为不可达不抛异常。"""
    profile = CapabilityProfile(capability=capability)
    try:
        profile.raw["models"] = len(adapter.list_models())
        profile.raw["reachable"] = True
    except ModelError:
        profile.raw["reachable"] = False
    profile.checked_at = _now()
    return profile


def probe(capability: Capability, adapter: OpenAICompatAdapter) -> CapabilityProfile:
    if capability == Capability.LLM:
        return probe_llm(adapter)
    if capability == Capability.EMBEDDING:
        return probe_embedding(adapter)
    return probe_reachable(capability, adapter)
