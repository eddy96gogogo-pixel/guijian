from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def list_hot_words(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT word FROM hot_words ORDER BY created_at, word"
    ).fetchall()
    return [r["word"] for r in rows]


def add_hot_word(conn: sqlite3.Connection, word: str) -> bool:
    word = word.strip()
    if not word:
        return False
    cur = conn.execute(
        "INSERT OR IGNORE INTO hot_words (word, created_at) VALUES (?, ?)", (word, _now())
    )
    conn.commit()
    return cur.rowcount > 0


def remove_hot_word(conn: sqlite3.Connection, word: str) -> bool:
    cur = conn.execute("DELETE FROM hot_words WHERE word = ?", (word.strip(),))
    conn.commit()
    return cur.rowcount > 0


def build_prompt(conn: sqlite3.Connection) -> str:
    """拼成 ASR 热词提示串（空格分隔），供本地或云端 ASR 偏置使用。"""
    return " ".join(list_hot_words(conn))
