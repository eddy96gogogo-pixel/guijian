from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from .. import repo


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_draft(
    conn: sqlite3.Connection,
    *,
    title: str,
    body: str,
    tags: list[str] | None = None,
    source_finding_id: int | None = None,
    source_note_id: int | None = None,
    kind: str = "missing_note",
) -> int:
    cur = conn.execute(
        "INSERT INTO drafts (kind, title, body, tags_json, source_finding_id, source_note_id, "
        "status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'draft', ?)",
        (
            kind,
            title,
            body,
            json.dumps(tags or [], ensure_ascii=False),
            source_finding_id,
            source_note_id,
            _now(),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_drafts(conn: sqlite3.Connection, status: str | None = "draft") -> list[dict]:
    sql = "SELECT * FROM drafts"
    params: tuple = ()
    if status:
        sql += " WHERE status = ?"
        params = (status,)
    sql += " ORDER BY id DESC"
    return [
        {
            "id": r["id"],
            "kind": r["kind"],
            "title": r["title"],
            "body": r["body"],
            "tags": json.loads(r["tags_json"] or "[]"),
            "source_finding_id": r["source_finding_id"],
            "source_note_id": r["source_note_id"],
            "status": r["status"],
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def get_draft(conn: sqlite3.Connection, draft_id: int) -> dict | None:
    for d in list_drafts(conn, status=None):
        if d["id"] == draft_id:
            return d
    return None


def update_draft(
    conn: sqlite3.Connection, draft_id: int, *, title: str | None = None, body: str | None = None
) -> None:
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None or row["status"] != "draft":
        raise ValueError("draft not found or not editable")
    conn.execute(
        "UPDATE drafts SET title = ?, body = ? WHERE id = ?",
        (title if title is not None else row["title"], body if body is not None else row["body"], draft_id),
    )
    conn.commit()


def accept_draft(conn: sqlite3.Connection, draft_id: int) -> int:
    """接受草稿：写入软件自己的笔记库（note_type='generated'），不改原 Markdown 文件。"""
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None:
        raise ValueError("draft not found")
    if row["status"] != "draft":
        raise ValueError(f"draft already {row['status']}")
    source_id = repo.upsert_source(conn, "generated", "generated")
    now = _now()
    cur = conn.execute(
        """INSERT INTO notes (source_id, rel_path, file_hash, title, note_type, body,
               word_count, file_mtime, created_at, updated_at, deep_status)
           VALUES (?, ?, ?, ?, 'generated', ?, ?, ?, ?, ?, 'done')""",
        (
            source_id,
            f"generated/{now}.md",
            now,
            row["title"],
            row["body"],
            len(row["body"]),
            0.0,
            now,
            now,
        ),
    )
    note_id = int(cur.lastrowid)
    conn.execute(
        "UPDATE notes SET tags_json = ? WHERE id = ?",
        (row["tags_json"] or "[]", note_id),
    )
    if row["source_note_id"] is not None:
        conn.execute(
            "INSERT OR IGNORE INTO note_links (note_id, target_note_id) VALUES (?, ?)",
            (note_id, row["source_note_id"]),
        )
    conn.execute(
        "UPDATE drafts SET status = 'accepted', decided_at = ? WHERE id = ?", (now, draft_id)
    )
    if row["source_finding_id"] is not None:
        conn.execute(
            "UPDATE review_findings SET status = 'drafted' WHERE id = ?", (row["source_finding_id"],)
        )
    conn.commit()
    return note_id


def reject_draft(conn: sqlite3.Connection, draft_id: int) -> None:
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None:
        raise ValueError("draft not found")
    if row["status"] != "draft":
        raise ValueError(f"draft already {row['status']}")
    conn.execute(
        "UPDATE drafts SET status = 'rejected', decided_at = ? WHERE id = ?", (_now(), draft_id)
    )
    if row["source_finding_id"] is not None:
        conn.execute(
            "UPDATE review_findings SET status = 'ignored' WHERE id = ?", (row["source_finding_id"],)
        )
    conn.commit()
