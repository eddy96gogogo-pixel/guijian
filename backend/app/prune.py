from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _now() -> datetime:
    return datetime.now(timezone.utc)


def prune_expired_audio(
    conn: sqlite3.Connection, *, now: datetime | None = None, delete_files: bool = True
) -> int:
    """删除过期音频：清 audio_assets.file_path 并删磁盘文件，转写与笔记保留。"""
    current = now or _now()
    rows = conn.execute(
        "SELECT id, file_path FROM audio_assets WHERE expires_at IS NOT NULL AND expires_at <= ?",
        (current.isoformat(timespec="seconds"),),
    ).fetchall()
    count = 0
    for r in rows:
        if delete_files:
            try:
                Path(r["file_path"]).unlink(missing_ok=True)
            except OSError:
                pass
        conn.execute(
            "UPDATE audio_assets SET file_path = '', expires_at = NULL WHERE id = ?", (r["id"],)
        )
        count += 1
    conn.commit()
    return count
