from __future__ import annotations

import json
import sqlite3
from typing import Any


def upsert_source(conn: sqlite3.Connection, path: str, kind: str = "markdown") -> int:
    row = conn.execute("SELECT id FROM sources WHERE path = ?", (path,)).fetchone()
    if row:
        return int(row["id"])
    cur = conn.execute("INSERT INTO sources (path, kind) VALUES (?, ?)", (path, kind))
    conn.commit()
    return int(cur.lastrowid)


def list_sources(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, path, kind, created_at, last_synced_at FROM sources ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]


def _row_to_note(row: sqlite3.Row) -> dict[str, Any]:
    note = dict(row)
    note["frontmatter"] = json.loads(note.pop("frontmatter_json", "{}") or "{}")
    note["tags"] = json.loads(note.pop("tags_json", "[]") or "[]")
    return note


def list_notes(
    conn: sqlite3.Connection, include_deleted: bool = False
) -> list[dict[str, Any]]:
    sql = (
        "SELECT id, source_id, rel_path, title, note_type, tags_json, body, word_count, "
        "deep_status, created_at, updated_at, deleted_at FROM notes"
    )
    if not include_deleted:
        sql += " WHERE deleted_at IS NULL"
    sql += " ORDER BY updated_at DESC, id DESC"
    return [_row_to_note(r) for r in conn.execute(sql).fetchall()]


def get_note_detail(conn: sqlite3.Connection, note_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    if row is None:
        return None
    note = _row_to_note(row)
    note["links"] = [
        r["target_title"]
        for r in conn.execute(
            "SELECT target_title FROM links WHERE note_id = ? ORDER BY id", (note_id,)
        )
    ]
    note["chunks"] = [
        dict(r)
        for r in conn.execute(
            "SELECT idx, heading, text, char_start, char_end FROM chunks "
            "WHERE note_id = ? ORDER BY idx",
            (note_id,),
        )
    ]
    return note
