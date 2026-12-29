from __future__ import annotations

import array
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

RRF_K = 60


@dataclass
class SearchHit:
    note_id: int
    chunk_id: int
    score: float
    snippet: str
    heading: str | None


def _escape_fts(query: str) -> str:
    return '"' + query.replace('"', '""') + '"'


def keyword_search(
    conn: sqlite3.Connection, query: str, limit: int = 10
) -> list[SearchHit]:
    """FTS5 trigram 检索；查询长度 < 3 时 trigram 无法命中，回退到 LIKE。"""
    query = query.strip()
    if not query:
        return []
    if len(query) >= 3:
        rows = conn.execute(
            """SELECT c.id AS chunk_id, c.note_id AS note_id, c.text AS text,
                      c.heading AS heading, bm25(chunks_fts) AS score
               FROM chunks_fts
               JOIN chunks c ON c.id = chunks_fts.rowid
               WHERE chunks_fts MATCH ?
               ORDER BY score
               LIMIT ?""",
            (_escape_fts(query), limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT id AS chunk_id, note_id, text, heading, 0.0 AS score
               FROM chunks
               WHERE text LIKE ? OR heading LIKE ?
               ORDER BY id
               LIMIT ?""",
            (f"%{query}%", f"%{query}%", limit),
        ).fetchall()
    return [
        SearchHit(
            note_id=int(r["note_id"]),
            chunk_id=int(r["chunk_id"]),
            score=float(r["score"]),
            snippet=str(r["text"])[:200],
            heading=r["heading"],
        )
        for r in rows
    ]


def _to_blob(vector: list[float]) -> bytes:
    return array.array("f", vector).tobytes()


def _from_blob(blob: bytes) -> array.array:
    a = array.array("f")
    a.frombytes(blob)
    return a


def _cosine(a: array.array, b: array.array) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def save_chunk_vector(
    conn: sqlite3.Connection,
    chunk_id: int,
    model: str,
    vector: list[float],
) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute(
        """INSERT INTO chunk_vectors (chunk_id, model, dim, vector, updated_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(chunk_id) DO UPDATE SET
               model = excluded.model, dim = excluded.dim,
               vector = excluded.vector, updated_at = excluded.updated_at""",
        (chunk_id, model, len(vector), _to_blob(vector), now),
    )


def vector_search(
    conn: sqlite3.Connection,
    query_vector: list[float],
    limit: int = 10,
    model: str | None = None,
) -> list[SearchHit]:
    """向量检索：纯 Python 余弦（个人笔记量级下足够快，无原生依赖）。"""
    sql = (
        "SELECT v.chunk_id AS chunk_id, v.vector AS vector, c.note_id AS note_id, "
        "c.text AS text, c.heading AS heading "
        "FROM chunk_vectors v JOIN chunks c ON c.id = v.chunk_id"
    )
    params: tuple = ()
    if model is not None:
        sql += " WHERE v.model = ?"
        params = (model,)
    rows = conn.execute(sql, params).fetchall()
    q = array.array("f", query_vector)
    scored = []
    for r in rows:
        vec = _from_blob(r["vector"])
        if len(vec) != len(q):
            continue
        scored.append((_cosine(q, vec), r))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        SearchHit(
            note_id=int(r["note_id"]),
            chunk_id=int(r["chunk_id"]),
            score=score,
            snippet=str(r["text"])[:200],
            heading=r["heading"],
        )
        for score, r in scored[:limit]
    ]


def hybrid_search(
    conn: sqlite3.Connection,
    query: str,
    embed_fn: Callable[[str], list[float]],
    limit: int = 10,
) -> list[SearchHit]:
    """FTS + 向量检索，用 RRF 融合；任一腿失败时退化为另一腿。"""
    keyword_hits: list[SearchHit] = []
    vector_hits: list[SearchHit] = []
    try:
        keyword_hits = keyword_search(conn, query, limit=limit * 2)
    except sqlite3.Error:
        keyword_hits = []
    try:
        query_vec = embed_fn(query)
        if query_vec:
            vector_hits = vector_search(conn, query_vec, limit=limit * 2)
    except Exception:
        vector_hits = []

    scores: dict[int, float] = {}
    meta: dict[int, SearchHit] = {}
    for hits in (keyword_hits, vector_hits):
        for rank, hit in enumerate(hits, start=1):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (RRF_K + rank)
            meta.setdefault(hit.chunk_id, hit)

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:limit]
    return [
        SearchHit(
            note_id=meta[cid].note_id,
            chunk_id=cid,
            score=score,
            snippet=meta[cid].snippet,
            heading=meta[cid].heading,
        )
        for cid, score in ranked
    ]
