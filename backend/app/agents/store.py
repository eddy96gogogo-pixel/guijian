from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def start_run(conn: sqlite3.Connection, agent: str, payload: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO agent_runs (agent, input_json, status, created_at) "
        "VALUES (?, ?, 'running', ?)",
        (agent, json.dumps(payload or {}, ensure_ascii=False), _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    status: str,
    output: Any = None,
    error: str | None = None,
) -> None:
    conn.execute(
        "UPDATE agent_runs SET status = ?, output_json = ?, error = ?, finished_at = ? "
        "WHERE id = ?",
        (
            status,
            json.dumps(output if output is not None else {}, ensure_ascii=False, default=str),
            error,
            _now(),
            run_id,
        ),
    )
    conn.commit()


def list_runs(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    rows = conn.execute(
        "SELECT id, agent, status, error, created_at, finished_at "
        "FROM agent_runs ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def save_topic(
    conn: sqlite3.Connection,
    name: str,
    summary: str,
    note_ids: list[int],
) -> int:
    now = _now()
    conn.execute(
        "INSERT INTO topics (name, summary, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(name) DO UPDATE SET summary = excluded.summary, updated_at = excluded.updated_at",
        (name, summary, now),
    )
    row = conn.execute("SELECT id FROM topics WHERE name = ?", (name,)).fetchone()
    topic_id = int(row["id"])
    conn.execute("DELETE FROM note_topics WHERE topic_id = ?", (topic_id,))
    existing_ids = {
        int(r["id"])
        for r in conn.execute("SELECT id FROM notes WHERE deleted_at IS NULL").fetchall()
    }
    conn.executemany(
        "INSERT OR IGNORE INTO note_topics (topic_id, note_id) VALUES (?, ?)",
        [(topic_id, nid) for nid in note_ids if int(nid) in existing_ids],
    )
    conn.commit()
    return topic_id


def list_topics(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, name, summary, updated_at FROM topics ORDER BY id").fetchall()
    result = []
    for r in rows:
        note_ids = [
            int(n["note_id"])
            for n in conn.execute(
                "SELECT note_id FROM note_topics WHERE topic_id = ? ORDER BY note_id",
                (r["id"],),
            )
        ]
        result.append(
            {"id": r["id"], "name": r["name"], "summary": r["summary"], "note_ids": note_ids}
        )
    return result


def save_brief(conn: sqlite3.Connection, kind: str, content: str) -> int:
    cur = conn.execute(
        "INSERT INTO briefs (kind, content, created_at) VALUES (?, ?, ?)",
        (kind, content, _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def latest_brief(conn: sqlite3.Connection, kind: str) -> dict | None:
    row = conn.execute(
        "SELECT id, kind, content, created_at FROM briefs WHERE kind = ? ORDER BY id DESC LIMIT 1",
        (kind,),
    ).fetchone()
    return dict(row) if row else None
