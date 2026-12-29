from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .parser import parse_markdown
from .scanner import iter_markdown_files, read_text


@dataclass
class SyncResult:
    added: int = 0
    updated: int = 0
    removed: int = 0
    unchanged: int = 0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sync_source(conn: sqlite3.Connection, source_id: int, root: Path) -> SyncResult:
    """只读扫描 root，按「rel_path + 内容哈希」增量同步 notes/links/chunks。

    原文件只读；磁盘上已消失的笔记做软删除（deleted_at），不物理删除。
    """
    root = root.resolve()
    result = SyncResult()
    seen: set[str] = set()
    existing = {
        r["rel_path"]: r
        for r in conn.execute(
            "SELECT id, rel_path, file_hash, deleted_at FROM notes WHERE source_id = ?",
            (source_id,),
        ).fetchall()
    }

    for path in iter_markdown_files(root):
        rel = path.relative_to(root).as_posix()
        seen.add(rel)
        data = path.read_bytes()
        file_hash = hashlib.sha256(data).hexdigest()
        mtime = path.stat().st_mtime
        row = existing.get(rel)
        if row is not None and row["file_hash"] == file_hash and row["deleted_at"] is None:
            result.unchanged += 1
            continue

        parsed = parse_markdown(read_text(path), fallback_title=path.stem)
        now = _now()
        fm_json = json.dumps(parsed.frontmatter, ensure_ascii=False, default=str)
        tags_json = json.dumps(parsed.tags, ensure_ascii=False)

        if row is None:
            cur = conn.execute(
                """INSERT INTO notes (source_id, rel_path, file_hash, title, note_type,
                       frontmatter_json, tags_json, body, word_count, file_mtime,
                       created_at, updated_at, deep_status)
                   VALUES (?, ?, ?, ?, 'markdown', ?, ?, ?, ?, ?, ?, ?, 'pending')""",
                (
                    source_id,
                    rel,
                    file_hash,
                    parsed.title,
                    fm_json,
                    tags_json,
                    parsed.body,
                    len(parsed.body),
                    mtime,
                    parsed.created_at,
                    now,
                ),
            )
            note_id = int(cur.lastrowid)
            result.added += 1
        else:
            note_id = int(row["id"])
            conn.execute(
                """UPDATE notes SET file_hash = ?, title = ?, frontmatter_json = ?,
                       tags_json = ?, body = ?, word_count = ?, file_mtime = ?,
                       created_at = ?, updated_at = ?, deleted_at = NULL,
                       deep_status = 'pending'
                   WHERE id = ?""",
                (
                    file_hash,
                    parsed.title,
                    fm_json,
                    tags_json,
                    parsed.body,
                    len(parsed.body),
                    mtime,
                    parsed.created_at,
                    now,
                    note_id,
                ),
            )
            if row["deleted_at"] is not None:
                result.added += 1
            else:
                result.updated += 1

        conn.execute("DELETE FROM links WHERE note_id = ?", (note_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO links (note_id, target_title) VALUES (?, ?)",
            [(note_id, t) for t in parsed.links],
        )
        conn.execute("DELETE FROM chunks WHERE note_id = ?", (note_id,))
        conn.executemany(
            "INSERT INTO chunks (note_id, idx, heading, text, char_start, char_end) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (note_id, c.idx, c.heading, c.text, c.char_start, c.char_end)
                for c in parsed.chunks
            ],
        )

    now = _now()
    for rel, row in existing.items():
        if rel not in seen and row["deleted_at"] is None:
            conn.execute("UPDATE notes SET deleted_at = ? WHERE id = ?", (now, row["id"]))
            result.removed += 1

    conn.execute("UPDATE sources SET last_synced_at = ? WHERE id = ?", (now, source_id))
    conn.commit()
    return result
