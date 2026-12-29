from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from .capabilities import Capability, CapabilityProfile, ModelConfig, ProviderKind

DEFAULT_TIER = "local"
TIERS = {"local", "hybrid", "cloud"}
ROUTES = {"default", "local", "configured"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _get_state(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


def set_model_config(conn: sqlite3.Connection, config: ModelConfig) -> None:
    conn.execute(
        """INSERT INTO model_configs
               (capability, kind, base_url, model, api_key, options_json, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(capability) DO UPDATE SET
               kind = excluded.kind, base_url = excluded.base_url, model = excluded.model,
               api_key = excluded.api_key, options_json = excluded.options_json,
               updated_at = excluded.updated_at""",
        (
            config.capability.value,
            config.kind.value,
            config.base_url,
            config.model,
            config.api_key,
            json.dumps(config.options, ensure_ascii=False),
            _now(),
        ),
    )
    conn.commit()


def get_model_config(conn: sqlite3.Connection, capability: Capability) -> ModelConfig | None:
    row = conn.execute(
        "SELECT * FROM model_configs WHERE capability = ?", (capability.value,)
    ).fetchone()
    if row is None:
        return None
    return ModelConfig(
        capability=capability,
        kind=ProviderKind(row["kind"]),
        base_url=row["base_url"],
        model=row["model"],
        api_key=row["api_key"],
        options=json.loads(row["options_json"] or "{}"),
    )


def get_runtime_tier(conn: sqlite3.Connection) -> str:
    return _get_state(conn, "runtime_tier") or DEFAULT_TIER


def set_runtime_tier(conn: sqlite3.Connection, tier: str) -> None:
    if tier not in TIERS:
        raise ValueError(f"invalid tier: {tier}")
    _set_state(conn, "runtime_tier", tier)


def get_allow_external(conn: sqlite3.Connection) -> bool:
    return _get_state(conn, "allow_external") == "1"


def set_allow_external(conn: sqlite3.Connection, allow: bool) -> None:
    _set_state(conn, "allow_external", "1" if allow else "0")


def get_monthly_budget(conn: sqlite3.Connection) -> float | None:
    value = _get_state(conn, "monthly_budget")
    return float(value) if value else None


def set_monthly_budget(conn: sqlite3.Connection, budget: float | None) -> None:
    _set_state(conn, "monthly_budget", "" if budget is None else str(budget))


def get_route(conn: sqlite3.Connection, task_class: str) -> str:
    row = conn.execute(
        "SELECT route FROM task_routes WHERE task_class = ?", (task_class,)
    ).fetchone()
    return row["route"] if row else "default"


def set_route(conn: sqlite3.Connection, task_class: str, route: str) -> None:
    if route not in ROUTES:
        raise ValueError(f"invalid route: {route}")
    conn.execute(
        "INSERT INTO task_routes (task_class, route) VALUES (?, ?) "
        "ON CONFLICT(task_class) DO UPDATE SET route = excluded.route",
        (task_class, route),
    )
    conn.commit()


def save_profile(conn: sqlite3.Connection, profile: CapabilityProfile) -> None:
    conn.execute(
        """INSERT INTO capability_profiles
               (capability, supports_stream, supports_json, supports_tools,
                embedding_dim, checked_at, raw_json)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(capability) DO UPDATE SET
               supports_stream = excluded.supports_stream,
               supports_json = excluded.supports_json,
               supports_tools = excluded.supports_tools,
               embedding_dim = excluded.embedding_dim,
               checked_at = excluded.checked_at,
               raw_json = excluded.raw_json""",
        (
            profile.capability.value,
            int(profile.supports_stream),
            int(profile.supports_json),
            int(profile.supports_tools),
            profile.embedding_dim,
            profile.checked_at or _now(),
            json.dumps(profile.raw, ensure_ascii=False),
        ),
    )
    conn.commit()


def get_profile(conn: sqlite3.Connection, capability: Capability) -> CapabilityProfile | None:
    row = conn.execute(
        "SELECT * FROM capability_profiles WHERE capability = ?", (capability.value,)
    ).fetchone()
    if row is None:
        return None
    return CapabilityProfile(
        capability=capability,
        supports_stream=bool(row["supports_stream"]),
        supports_json=bool(row["supports_json"]),
        supports_tools=bool(row["supports_tools"]),
        embedding_dim=row["embedding_dim"],
        checked_at=row["checked_at"],
        raw=json.loads(row["raw_json"] or "{}"),
    )


def record_usage(
    conn: sqlite3.Connection,
    capability: Capability,
    provider: str,
    *,
    cost: float = 0.0,
    tokens_in: int = 0,
    tokens_out: int = 0,
) -> None:
    conn.execute(
        "INSERT INTO usage_log (capability, provider, cost, tokens_in, tokens_out, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (capability.value, provider, cost, tokens_in, tokens_out, _now()),
    )
    conn.commit()


def month_spend(conn: sqlite3.Connection, now: datetime | None = None) -> float:
    current = now or datetime.now(timezone.utc)
    prefix = current.strftime("%Y-%m")
    row = conn.execute(
        "SELECT COALESCE(SUM(cost), 0) AS total FROM usage_log "
        "WHERE substr(created_at, 1, 7) = ?",
        (prefix,),
    ).fetchone()
    return float(row["total"])
