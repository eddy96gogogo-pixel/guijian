from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from enum import Enum
from typing import Callable, TypeVar

from . import model_store
from .capabilities import Capability, ModelConfig, ModelError, ProviderKind

T = TypeVar("T")

DEFAULT_LOCAL_LLM_MODEL = "qwen3-4b-instruct-q4"


class TaskClass(str, Enum):
    LIGHT = "light"
    HEAVY = "heavy"


@dataclass
class ResolvedRoute:
    task_class: TaskClass
    primary: ModelConfig
    fallback: ModelConfig | None
    reason: str


def local_llm_config() -> ModelConfig:
    return ModelConfig(
        capability=Capability.LLM,
        kind=ProviderKind.BUILTIN_LOCAL,
        model=DEFAULT_LOCAL_LLM_MODEL,
    )


def _with_gates(
    conn: sqlite3.Connection,
    task_class: TaskClass,
    configured: ModelConfig,
    local: ModelConfig,
) -> ResolvedRoute:
    if not model_store.get_allow_external(conn):
        return ResolvedRoute(task_class, local, None, "external_blocked")
    budget = model_store.get_monthly_budget(conn)
    if budget is not None and model_store.month_spend(conn) >= budget:
        return ResolvedRoute(task_class, local, None, "budget_exceeded")
    return ResolvedRoute(task_class, configured, local, "configured")


def resolve_llm_route(conn: sqlite3.Connection, task_class: TaskClass) -> ResolvedRoute:
    local = local_llm_config()
    tier = model_store.get_runtime_tier(conn)
    configured = model_store.get_model_config(conn, Capability.LLM)
    route = model_store.get_route(conn, task_class.value)

    if route == "local":
        return ResolvedRoute(task_class, local, None, "route_override_local")

    if route == "configured":
        if configured is None:
            return ResolvedRoute(task_class, local, None, "configured_missing")
        if configured.kind == ProviderKind.BUILTIN_LOCAL:
            return ResolvedRoute(task_class, configured, None, "configured_local")
        return _with_gates(conn, task_class, configured, local)

    # 跟随默认
    if task_class == TaskClass.LIGHT:
        return ResolvedRoute(task_class, local, None, "light_default_local")
    if tier == "local":
        return ResolvedRoute(task_class, local, None, "tier_local")
    if configured is None:
        return ResolvedRoute(task_class, local, None, "configured_missing")
    if configured.kind == ProviderKind.BUILTIN_LOCAL:
        return ResolvedRoute(task_class, configured, None, "configured_local")
    return _with_gates(conn, task_class, configured, local)


def run_llm_with_fallback(
    conn: sqlite3.Connection,
    task_class: TaskClass,
    fn: Callable[[ModelConfig], T],
) -> tuple[T, ModelConfig]:
    """执行 fn(config)；主选失败时自动用本地兜底。"""
    route = resolve_llm_route(conn, task_class)
    try:
        return fn(route.primary), route.primary
    except ModelError:
        if route.fallback is None:
            raise
        return fn(route.fallback), route.fallback
