from __future__ import annotations

import sqlite3


def delete_note_fts(conn: sqlite3.Connection, note_id: int) -> None:
    conn.execute(
        "DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE note_id = ?)",
        (note_id,),
    )


def index_note_fts(conn: sqlite3.Connection, note_id: int) -> int:
    """把一条笔记的所有 chunks 写入 FTS5（先删旧条目）。返回写入条数。"""
    delete_note_fts(conn, note_id)
    rows = conn.execute(
        "SELECT id, text, heading FROM chunks WHERE note_id = ? ORDER BY idx",
        (note_id,),
    ).fetchall()
    conn.executemany(
        "INSERT INTO chunks_fts(rowid, text, heading) VALUES (?, ?, ?)",
        [(r["id"], r["text"], r["heading"] or "") for r in rows],
    )
    return len(rows)


def rebuild_all_fts(conn: sqlite3.Connection) -> int:
    """全量重建 FTS 索引：清空后按 chunks 表重灌。返回写入条数。"""
    conn.execute("DELETE FROM chunks_fts")
    rows = conn.execute("SELECT id, text, heading FROM chunks ORDER BY id").fetchall()
    conn.executemany(
        "INSERT INTO chunks_fts(rowid, text, heading) VALUES (?, ?, ?)",
        [(r["id"], r["text"], r["heading"] or "") for r in rows],
    )
    conn.commit()
    return len(rows)
