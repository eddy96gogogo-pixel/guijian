from __future__ import annotations

import json
from typing import Any, Callable

from ..capabilities import ModelConfig, ModelError

ChatFn = Callable[..., str]


def call_chat(chat_fn: ChatFn, messages: list[dict], *, json_mode: bool = False) -> str:
    """调用 chat_fn；json_mode=True 时请求模型按 JSON 对象输出。

    兼容只接受单参数的 chat_fn（旧实现 / 测试里的假函数）：收到 TypeError 时退回普通调用。
    """
    if not json_mode:
        return chat_fn(messages)
    try:
        return chat_fn(messages, json_mode=True)
    except TypeError as exc:
        if "json_mode" in str(exc):
            return chat_fn(messages)
        raise
    except ModelError:
        # 某些 OpenAI 兼容服务不支持 response_format=json_object → 退回普通调用（靠提示词约束）
        return chat_fn(messages)


def build_chat_fn(config: ModelConfig) -> ChatFn:
    """把 ModelConfig 包成 chat_fn(messages) -> str（通过 langchain-openai 走 OpenAI 兼容接口）。"""
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI

    if not config.base_url:
        raise ModelError("base_url is required to build chat model")

    llm = ChatOpenAI(
        base_url=config.base_url,
        api_key=config.api_key or "not-needed",
        model=config.model or "local",
        temperature=float(config.options.get("temperature", 0.2)),
    )

    def chat_fn(messages: list[dict]) -> str:
        lc_messages = []
        for m in messages:
            if m["role"] == "system":
                lc_messages.append(SystemMessage(content=m["content"]))
            else:
                lc_messages.append(HumanMessage(content=m["content"]))
        response = llm.invoke(lc_messages)
        content = response.content
        return content if isinstance(content, str) else str(content)

    return chat_fn


def parse_json_object(text: str) -> dict[str, Any]:
    """从模型输出中提取 JSON 对象；容忍 ```json 代码块包裹。"""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:]
        stripped = stripped.strip()
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ModelError(f"model did not return valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ModelError("model JSON must be an object")
    return data
