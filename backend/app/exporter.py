from __future__ import annotations

import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path


def _safe_name(title: str, fallback: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\n\r\t]+', "_", title or "").strip().strip(".")
    return name[:80] or fallback


def export_markdown(conn: sqlite3.Connection, target_dir: Path) -> int:
    """把当前未删除的笔记导出为 Markdown 文件到 target_dir（不覆盖原笔记文件夹）。"""
    target_dir.mkdir(parents=True, exist_ok=True)
    rows = conn.execute(
        "SELECT id, title, body, note_type, tags_json, updated_at FROM notes "
        "WHERE deleted_at IS NULL ORDER BY id"
    ).fetchall()
    count = 0
    for r in rows:
        name = _safe_name(r["title"], f"note-{r['id']}")
        path = target_dir / f"{r['id']:04d}-{name}.md"
        header = (
            f"---\ntitle: {r['title']}\ntype: {r['note_type']}\nupdated: {r['updated_at']}\n---\n\n"
        )
        path.write_text(header + (r["body"] or ""), encoding="utf-8")
        count += 1
    return count


def backup(conn: sqlite3.Connection, db_path: Path, target_dir: Path) -> dict:
    """备份：复制 SQLite 数据库 + 导出全部笔记 Markdown 到带时间戳的子目录。"""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = target_dir / f"shiyu-backup-{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    conn.commit()
    shutil.copy2(db_path, backup_dir / "shiyu.db")
    count = export_markdown(conn, backup_dir / "notes")
    return {"path": str(backup_dir), "notes_exported": count}
