from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from . import indexing, search

EmbedFn = Callable[[str], list[float]]


@dataclass
class FastOrganizeResult:
    notes_indexed: int = 0
    chunks_indexed: int = 0
    chunks_embedded: int = 0
    links_resolved: int = 0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def embed_note_chunks(
    conn: sqlite3.Connection,
    note_id: int,
    embed_fn: EmbedFn,
    model: str,
) -> int:
    """为一条笔记里还没有向量的 chunks 生成向量。返回新生成的条数。"""
    rows = conn.execute(
        """SELECT c.id AS id, c.text AS text FROM chunks c
           LEFT JOIN chunk_vectors v ON v.chunk_id = c.id
           WHERE c.note_id = ? AND (v.chunk_id IS NULL OR v.model != ?)
           ORDER BY c.id""",
        (note_id, model),
    ).fetchall()
    count = 0
    for r in rows:
        vector = embed_fn(str(r["text"]))
        if not vector:
            continue
        search.save_chunk_vector(conn, int(r["id"]), model, vector)
        count += 1
    return count


def resolve_links(conn: sqlite3.Connection) -> int:
    """把 links.target_title 解析到实际笔记（按标题或文件名匹配，忽略大小写）。"""
    conn.execute("DELETE FROM note_links")
    rows = conn.execute(
        """SELECT l.note_id AS note_id, l.target_title AS target, n.id AS target_id
           FROM links l
           JOIN notes n ON n.deleted_at IS NULL AND (
                lower(n.title) = lower(l.target_title)
                OR lower(n.rel_path) = lower(l.target_title) || '.md'
                OR lower(n.rel_path) = lower(l.target_title) || '.markdown'
           )
           WHERE l.note_id != n.id"""
    ).fetchall()
    conn.executemany(
        "INSERT OR IGNORE INTO note_links (note_id, target_note_id) VALUES (?, ?)",
        [(int(r["note_id"]), int(r["target_id"])) for r in rows],
    )
    return len(rows)


def fast_organize(
    conn: sqlite3.Connection,
    *,
    embed_fn: EmbedFn | None = None,
    embedding_model: str = "bge-small-zh",
    note_ids: list[int] | None = None,
    force: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> FastOrganizeResult:
    """快速整理（不调用 LLM）：FTS 索引 + 向量化 + 双链解析。

    默认只处理未删除且未整理过（indexed_at IS NULL）的笔记；note_ids 可指定子集；
    force=True 时重跑全部笔记（换 embedding 模型后可重新嵌入）。
    """
    result = FastOrganizeResult()
    if note_ids is None:
        if force:
            rows = conn.execute(
                "SELECT id FROM notes WHERE deleted_at IS NULL ORDER BY id"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id FROM notes WHERE deleted_at IS NULL AND indexed_at IS NULL ORDER BY id"
            ).fetchall()
        target_ids = [int(r["id"]) for r in rows]
    else:
        target_ids = list(note_ids)
    total = len(target_ids)

    for done, note_id in enumerate(target_ids, start=1):
        result.chunks_indexed += indexing.index_note_fts(conn, note_id)
        result.notes_indexed += 1
        if embed_fn is not None:
            result.chunks_embedded += embed_note_chunks(
                conn, note_id, embed_fn, embedding_model
            )
        conn.execute("UPDATE notes SET indexed_at = ? WHERE id = ?", (_now(), note_id))
        conn.commit()
        if progress is not None:
            progress(done, total)

    result.links_resolved = resolve_links(conn)
    conn.commit()
    return result
