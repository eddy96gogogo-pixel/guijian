from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from . import model_store
from .capabilities import ASRResult, Capability, ModelConfig, ProviderKind, TTSResult
from .openai_compat import OpenAICompatAdapter

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}


@dataclass
class Runtime:
    chat_fn: Callable[..., str] | None = None
    asr_fn: Callable[[bytes, str], ASRResult] | None = None
    tts_fn: Callable[[str, str | None], TTSResult] | None = None
    embed_fn: Callable[[str], list[float]] | None = None
    ocr_fn: Callable[[bytes, str], str] | None = None
    blocking_reason: str = "模型未配置"


def _is_local_url(url: str | None) -> bool:
    if not url:
        return True
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return True
    return host in LOCAL_HOSTS


def _needs_external(config: ModelConfig) -> bool:
    """是否需要外发开关：云 API 一律需要；自部署仅当不是本机回环地址时需要。"""
    if config.kind == ProviderKind.CLOUD:
        return True
    if config.kind == ProviderKind.OPENAI_COMPAT:
        return not _is_local_url(config.base_url)
    return False


def _hot_words_prompt(db_path: Path) -> str | None:
    """读取热词词典拼成 ASR 提示串；读不到就返回 None。"""
    try:
        from . import db as db_mod
        from .hot_words import build_prompt

        c = db_mod.connect(db_path)
        try:
            prompt = build_prompt(c)
        finally:
            c.close()
        return prompt or None
    except Exception:  # noqa: BLE001
        return None


def _make_chat_fn(adapter: OpenAICompatAdapter):
    """组装 chat_fn(messages, json_mode=False) -> str。"""

    def chat_fn(messages: list[dict], *, json_mode: bool = False) -> str:
        return adapter.chat(messages, json_mode=json_mode).text

    return chat_fn


def build_runtime(
    conn: sqlite3.Connection,
    *,
    data_dir: Path,
    fallback: Runtime | None = None,
    db_path: Path | None = None,
) -> Runtime:
    """按库里的模型配置（model_configs + 运行档位 + 外发开关 + 预算）组装运行时函数。

    - LLM：cloud / 自部署（openai_compat）→ 走 OpenAI-compatible /chat/completions；
            builtin_local（或缺省）→ 启动 llama-server 子进程当 OpenAI 兼容服务用。
    - ASR / TTS：openai_compat / cloud → 走对应接口；builtin_local / 未配置 → 不可用。
    - 外发开关：本机回环地址视为本地（不需要外发开关），云 API 或远程地址需要。
    - 任何一环不可用都返回 None + 可读原因，不抛异常。
    """
    runtime = Runtime()
    allow_external = model_store.get_allow_external(conn)
    budget = model_store.get_monthly_budget(conn)
    budget_exhausted = budget is not None and model_store.month_spend(conn) >= budget

    # ---- LLM ----
    try:
        llm_cfg = model_store.get_model_config(conn, Capability.LLM)
        if llm_cfg is not None and llm_cfg.kind in {ProviderKind.CLOUD, ProviderKind.OPENAI_COMPAT}:
            if _needs_external(llm_cfg) and not allow_external:
                runtime.blocking_reason = "外发开关未开启，无法使用云或远程模型"
            elif budget_exhausted:
                runtime.blocking_reason = "本月云预算已用尽"
            else:
                adapter = OpenAICompatAdapter(llm_cfg)
                runtime.chat_fn = _make_chat_fn(adapter)
        else:
            from .local_engine import LlamaServer

            binary = data_dir / "models" / "llama-server"
            model_path = data_dir / "models" / "qwen3-4b-instruct-q4.gguf"
            if binary.exists() and model_path.exists():
                server = LlamaServer(binary, model_path, 0)
                try:
                    server.start()
                    cfg = ModelConfig(
                        capability=Capability.LLM,
                        kind=ProviderKind.OPENAI_COMPAT,
                        base_url=server.base_url,
                        model="qwen3-4b-instruct-q4",
                    )
                    adapter = OpenAICompatAdapter(cfg)
                    runtime.chat_fn = _make_chat_fn(adapter)
                except Exception as exc:  # noqa: BLE001
                    runtime.blocking_reason = f"llama-server 启动失败：{exc}"
            else:
                runtime.blocking_reason = (
                    "未配置 LLM：请选择云 API / 自部署，或在数据目录 models/ 放入 llama-server 与 Qwen3-4B GGUF"
                )
    except Exception as exc:  # noqa: BLE001
        runtime.blocking_reason = f"LLM 初始化失败：{exc}"

    # ---- ASR ----
    try:
        asr_cfg = model_store.get_model_config(conn, Capability.ASR)
        if (
            asr_cfg is not None
            and asr_cfg.kind in {ProviderKind.CLOUD, ProviderKind.OPENAI_COMPAT}
            and (allow_external or not _needs_external(asr_cfg))
        ):
            adapter = OpenAICompatAdapter(asr_cfg)

            def _asr(data, filename, a=adapter, dbp=db_path):
                prompt = _hot_words_prompt(dbp) if dbp is not None else None
                return a.transcribe(data, filename, prompt=prompt)

            runtime.asr_fn = _asr
    except Exception:  # noqa: BLE001
        pass

    # ---- TTS ----
    try:
        tts_cfg = model_store.get_model_config(conn, Capability.TTS)
        if (
            tts_cfg is not None
            and tts_cfg.kind in {ProviderKind.CLOUD, ProviderKind.OPENAI_COMPAT}
            and (allow_external or not _needs_external(tts_cfg))
        ):
            adapter = OpenAICompatAdapter(tts_cfg)
            runtime.tts_fn = lambda text, voice, a=adapter: a.synthesize(text, voice=voice)
    except Exception:  # noqa: BLE001
        pass

    # ---- EMBEDDING ----
    try:
        emb_cfg = model_store.get_model_config(conn, Capability.EMBEDDING)
        if (
            emb_cfg is not None
            and emb_cfg.kind in {ProviderKind.CLOUD, ProviderKind.OPENAI_COMPAT}
            and (allow_external or not _needs_external(emb_cfg))
        ):
            adapter = OpenAICompatAdapter(emb_cfg)

            def _embed(text, a=adapter):
                result = a.embed([text])
                return result.vectors[0] if result.vectors else []

            runtime.embed_fn = _embed
    except Exception:  # noqa: BLE001
        pass

    # ---- OCR ----
    try:
        ocr_cfg = model_store.get_model_config(conn, Capability.OCR)
        if (
            ocr_cfg is not None
            and ocr_cfg.kind in {ProviderKind.CLOUD, ProviderKind.OPENAI_COMPAT}
            and (allow_external or not _needs_external(ocr_cfg))
        ):
            adapter = OpenAICompatAdapter(ocr_cfg)
            runtime.ocr_fn = lambda image, mime, a=adapter: a.ocr_image(image, mime=mime).text
    except Exception:  # noqa: BLE001
        pass

    if fallback is not None:
        runtime.chat_fn = runtime.chat_fn or fallback.chat_fn
        runtime.asr_fn = runtime.asr_fn or fallback.asr_fn
        runtime.tts_fn = runtime.tts_fn or fallback.tts_fn
        runtime.embed_fn = runtime.embed_fn or fallback.embed_fn
        runtime.ocr_fn = runtime.ocr_fn or fallback.ocr_fn
        if runtime.blocking_reason.startswith("未配置") and fallback.chat_fn is not None:
            runtime.blocking_reason = fallback.blocking_reason
    return runtime


def apply_runtime(app_state, runtime: Runtime) -> None:
    app_state.chat_fn = runtime.chat_fn
    if runtime.asr_fn is not None:
        app_state.asr_fn = runtime.asr_fn
    if runtime.tts_fn is not None:
        app_state.tts_fn = runtime.tts_fn
    if runtime.embed_fn is not None:
        app_state.embed_fn = runtime.embed_fn
    if runtime.ocr_fn is not None:
        app_state.ocr_fn = runtime.ocr_fn
    app_state.runtime = runtime
