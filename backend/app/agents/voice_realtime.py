from __future__ import annotations

import sqlite3
from urllib.parse import urlparse

from .. import model_store
from ..capabilities import Capability, ModelConfig, ProviderKind

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}


def _is_local_url(url: str | None) -> bool:
    if not url:
        return True
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return True
    return host in LOCAL_HOSTS


def _needs_external(config: ModelConfig) -> bool:
    if config.kind == ProviderKind.CLOUD:
        return True
    if config.kind == ProviderKind.OPENAI_COMPAT:
        return not _is_local_url(config.base_url)
    return False


def realtime_available(conn: sqlite3.Connection) -> dict:
    """返回 {"available": bool, "reason": str}。

    可用条件：存在 LLM 的云 API 或非本机自部署配置，且外发开关已打开。
    """
    config = model_store.get_model_config(conn, Capability.LLM)
    if config is None:
        return {"available": False, "reason": "未配置 LLM；语音实时需要 GPU 自部署或云 API"}
    if not _needs_external(config):
        return {"available": False, "reason": "当前为本地 CPU 模型，仅支持文字流式多轮"}
    if not model_store.get_allow_external(conn):
        return {"available": False, "reason": "外发开关未开启，无法使用云或远程模型"}
    budget = model_store.get_monthly_budget(conn)
    if budget is not None and model_store.month_spend(conn) >= budget:
        return {"available": False, "reason": "本月云预算已用尽"}
    return {"available": True, "reason": "ok"}
