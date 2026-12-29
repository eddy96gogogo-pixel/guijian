from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime

from . import db


def _get(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def _set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


def get_schedule(conn: sqlite3.Connection) -> dict:
    return {
        "daily_enabled": _get(conn, "sched:daily_enabled", "1") == "1",
        "daily_time": _get(conn, "sched:daily_time", "08:00"),
        "weekly_enabled": _get(conn, "sched:weekly_enabled", "1") == "1",
        "weekly_time": _get(conn, "sched:weekly_time", "20:00"),
        "last_daily": _get(conn, "sched:daily_last", ""),
        "last_weekly": _get(conn, "sched:weekly_last", ""),
    }


def set_schedule(
    conn: sqlite3.Connection,
    *,
    daily_enabled: bool | None = None,
    daily_time: str | None = None,
    weekly_enabled: bool | None = None,
    weekly_time: str | None = None,
) -> dict:
    if daily_enabled is not None:
        _set(conn, "sched:daily_enabled", "1" if daily_enabled else "0")
    if daily_time is not None:
        _set(conn, "sched:daily_time", daily_time)
    if weekly_enabled is not None:
        _set(conn, "sched:weekly_enabled", "1" if weekly_enabled else "0")
    if weekly_time is not None:
        _set(conn, "sched:weekly_time", weekly_time)
    return get_schedule(conn)


def _hhmm_ok(now: datetime, hhmm: str) -> bool:
    try:
        hh, mm = (int(x) for x in hhmm.split(":"))
    except ValueError:
        return False
    return (now.hour, now.minute) >= (hh, mm)


def due_daily(now: datetime, last: str, daily_time: str = "08:00") -> bool:
    today = now.strftime("%Y-%m-%d")
    return last != today and _hhmm_ok(now, daily_time)


def due_weekly(now: datetime, last: str, weekly_time: str = "20:00") -> bool:
    """每周日（weekday 6）到点执行。"""
    if now.weekday() != 6:
        return False
    today = now.strftime("%Y-%m-%d")
    return last != today and _hhmm_ok(now, weekly_time)


def run_due(conn: sqlite3.Connection, app_state, now: datetime | None = None) -> list[str]:
    """检查并执行到期的定时任务；返回执行了的任务名列表。"""
    from .agents.composer import compose_weekly
    from .agents.proactive import generate_daily_brief

    now = now or datetime.now()
    schedule = get_schedule(conn)
    chat_fn = getattr(app_state, "chat_fn", None)
    if chat_fn is None:
        return []
    ran: list[str] = []
    if schedule["daily_enabled"] and due_daily(now, schedule["last_daily"], schedule["daily_time"]):
        try:
            generate_daily_brief(conn, chat_fn)
            _set(conn, "sched:daily_last", now.strftime("%Y-%m-%d"))
            ran.append("daily")
        except Exception:  # noqa: BLE001
            pass
    if schedule["weekly_enabled"] and due_weekly(now, schedule["last_weekly"], schedule["weekly_time"]):
        try:
            compose_weekly(conn, chat_fn)
            _set(conn, "sched:weekly_last", now.strftime("%Y-%m-%d"))
            ran.append("weekly")
        except Exception:  # noqa: BLE001
            pass
    return ran


def start_scheduler(app, interval_seconds: float = 30.0) -> asyncio.Task:
    """后台循环：每 30 秒检查一次是否到期。"""

    async def loop():
        while True:
            try:
                await asyncio.sleep(interval_seconds)
                cfg = app.state.settings
                conn = db.connect(cfg.db_path)
                try:
                    run_due(conn, app.state)
                finally:
                    conn.close()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                await asyncio.sleep(5)

    return asyncio.create_task(loop())
