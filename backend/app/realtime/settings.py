from __future__ import annotations

import sqlite3

DEFAULTS = {
    "provider": "batch",        # batch | self_hosted | cloud
    "transport": "ws",          # ws | webrtc
    "cloud_endpoint": "",
    "cloud_model": "gpt-4o-transcribe",
    "cloud_api_key": "",
    "self_hosted_endpoint": "",
}
PREFIX = "realtime:"


def _get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute(
        "SELECT value FROM app_state WHERE key = ?", (f"{PREFIX}{key}",)
    ).fetchone()
    return row["value"] if row else None


def _set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (f"{PREFIX}{key}", value),
    )


def get_realtime_settings(conn: sqlite3.Connection) -> dict:
    out = {}
    for key, default in DEFAULTS.items():
        value = _get(conn, key)
        out[key] = default if value is None else value
    return out


def set_realtime_settings(conn: sqlite3.Connection, **kwargs) -> dict:
    for key, value in kwargs.items():
        if key not in DEFAULTS or value is None:
            continue
        _set(conn, key, str(value))
    conn.commit()
    return get_realtime_settings(conn)


def public_settings(settings: dict) -> dict:
    """对外返回时隐藏 api key 明文。"""
    out = dict(settings)
    key = out.pop("cloud_api_key", "")
    out["has_cloud_api_key"] = bool(key)
    return out
