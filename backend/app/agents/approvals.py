from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable

KNOWN_ACTIONS = {"merge_notes", "rewrite_note", "create_topic"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def propose(conn: sqlite3.Connection, action: str, payload: dict) -> int:
    if action not in KNOWN_ACTIONS:
        raise ValueError(f"unknown action: {action}")
    cur = conn.execute(
        "INSERT INTO approvals (action, payload_json, status, created_at) "
        "VALUES (?, ?, 'pending', ?)",
        (action, json.dumps(payload, ensure_ascii=False), _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_approvals(conn: sqlite3.Connection, status: str | None = None) -> list[dict]:
    sql = (
        "SELECT id, action, payload_json, status, created_at, decided_at FROM approvals"
    )
    params: tuple = ()
    if status:
        sql += " WHERE status = ?"
        params = (status,)
    sql += " ORDER BY id DESC"
    rows = conn.execute(sql, params).fetchall()
    return [
        {
            "id": r["id"],
            "action": r["action"],
            "payload": json.loads(r["payload_json"] or "{}"),
            "status": r["status"],
            "created_at": r["created_at"],
            "decided_at": r["decided_at"],
        }
        for r in rows
    ]


def decide(
    conn: sqlite3.Connection,
    approval_id: int,
    approve: bool,
    executor: Callable[[sqlite3.Connection, str, dict], Any] | None = None,
) -> dict:
    row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if row is None:
        raise ValueError("approval not found")
    if row["status"] != "pending":
        raise ValueError(f"approval already {row['status']}")
    payload = json.loads(row["payload_json"] or "{}")
    if approve and executor is not None:
        executor(conn, row["action"], payload)
    conn.execute(
        "UPDATE approvals SET status = ?, decided_at = ? WHERE id = ?",
        ("approved" if approve else "rejected", _now(), approval_id),
    )
    conn.commit()
    return {
        "id": approval_id,
        "status": "approved" if approve else "rejected",
        "action": row["action"],
    }


def default_executor(conn: sqlite3.Connection, action: str, payload: dict) -> None:
    """默认执行器：只处理安全的内部写操作，不写回原 Markdown 文件。"""
    if action == "create_topic":
        from . import store

        store.save_topic(
            conn,
            str(payload.get("name") or "未命名主题"),
            str(payload.get("summary") or ""),
            [int(i) for i in payload.get("note_ids") or []],
        )
