from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

JobHandler = Callable[[sqlite3.Connection, dict, "Job"], None]


@dataclass
class Job:
    id: int
    kind: str
    payload: dict
    status: str
    progress: int
    total: int
    error: str | None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def enqueue(conn: sqlite3.Connection, kind: str, payload: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO jobs (kind, payload_json, status, created_at) VALUES (?, ?, 'pending', ?)",
        (kind, json.dumps(payload or {}, ensure_ascii=False), _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def _row_to_job(row: sqlite3.Row) -> Job:
    return Job(
        id=int(row["id"]),
        kind=row["kind"],
        payload=json.loads(row["payload_json"] or "{}"),
        status=row["status"],
        progress=int(row["progress"]),
        total=int(row["total"]),
        error=row["error"],
    )


def get_job(conn: sqlite3.Connection, job_id: int) -> Job | None:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _row_to_job(row) if row else None


def list_jobs(conn: sqlite3.Connection, limit: int = 20) -> list[Job]:
    rows = conn.execute(
        "SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [_row_to_job(r) for r in rows]


def update_progress(conn: sqlite3.Connection, job_id: int, progress: int, total: int) -> None:
    conn.execute(
        "UPDATE jobs SET progress = ?, total = ? WHERE id = ?", (progress, total, job_id)
    )
    conn.commit()


def claim_next(conn: sqlite3.Connection) -> Job | None:
    row = conn.execute(
        "SELECT * FROM jobs WHERE status = 'pending' ORDER BY id LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    conn.execute(
        "UPDATE jobs SET status = 'running', started_at = ? WHERE id = ?",
        (_now(), row["id"]),
    )
    conn.commit()
    return get_job(conn, int(row["id"]))


def run_pending(
    conn: sqlite3.Connection,
    handlers: dict[str, JobHandler],
    *,
    limit: int | None = None,
) -> int:
    """按 FIFO 执行 pending 任务；失败置 failed 并记录 error，不中断后续任务。"""
    processed = 0
    while limit is None or processed < limit:
        job = claim_next(conn)
        if job is None:
            break
        handler = handlers.get(job.kind)
        try:
            if handler is None:
                raise ValueError(f"unknown job kind: {job.kind}")
            handler(conn, job.payload, job)
            conn.execute(
                "UPDATE jobs SET status = 'done', finished_at = ? WHERE id = ?",
                (_now(), job.id),
            )
        except Exception as exc:  # noqa: BLE001
            conn.execute(
                "UPDATE jobs SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
                (str(exc)[:500], _now(), job.id),
            )
        finally:
            conn.commit()
        processed += 1
    return processed
