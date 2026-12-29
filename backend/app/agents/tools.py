from __future__ import annotations

import sqlite3
from typing import Any, Callable

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "search_notes",
        "description": "按关键词搜索笔记，返回命中的笔记 id、标题与片段",
        "args": {"query": "string", "limit": "int, optional"},
    },
    {
        "name": "read_note",
        "description": "读取一条笔记的标题、正文与派生摘要",
        "args": {"note_id": "int"},
    },
    {
        "name": "get_transcript",
        "description": "读取语音笔记的带时间戳转写",
        "args": {"note_id": "int"},
    },
    {
        "name": "list_todos",
        "description": "列出当前待办",
        "args": {},
    },
]


def search_notes(conn: sqlite3.Connection, query: str, limit: int = 5) -> list[dict]:
    from ..search import keyword_search

    hits = keyword_search(conn, query, limit=limit)
    result = []
    for h in hits:
        row = conn.execute(
            "SELECT title FROM notes WHERE id = ? AND deleted_at IS NULL", (h.note_id,)
        ).fetchone()
        if row is None:
            continue
        result.append(
            {
                "note_id": h.note_id,
                "title": row["title"],
                "snippet": h.snippet,
                "heading": h.heading,
                "score": h.score,
            }
        )
    return result


def read_note(conn: sqlite3.Connection, note_id: int) -> dict | None:
    row = conn.execute(
        "SELECT id, title, body, note_type, deep_status FROM notes "
        "WHERE id = ? AND deleted_at IS NULL",
        (note_id,),
    ).fetchone()
    if row is None:
        return None
    derived = conn.execute(
        "SELECT summary FROM note_derived WHERE note_id = ?", (note_id,)
    ).fetchone()
    return {
        "note_id": row["id"],
        "title": row["title"],
        "body": row["body"],
        "note_type": row["note_type"],
        "summary": derived["summary"] if derived else None,
    }


def get_transcript(conn: sqlite3.Connection, note_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT idx, start_s, end_s, text FROM transcript_segments "
        "WHERE note_id = ? ORDER BY idx",
        (note_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def list_todos(conn: sqlite3.Connection, include_done: bool = False) -> list[dict]:
    sql = (
        "SELECT t.id, t.note_id, t.text, t.due, t.done FROM todos t "
        "JOIN notes n ON n.id = t.note_id WHERE n.deleted_at IS NULL"
    )
    if not include_done:
        sql += " AND t.done = 0"
    sql += " ORDER BY t.id"
    return [dict(r) for r in conn.execute(sql).fetchall()]


TOOL_FUNCS: dict[str, Callable[..., Any]] = {
    "search_notes": search_notes,
    "read_note": read_note,
    "get_transcript": get_transcript,
    "list_todos": list_todos,
}


def execute(conn: sqlite3.Connection, name: str, args: dict[str, Any] | None = None) -> Any:
    func = TOOL_FUNCS.get(name)
    if func is None:
        raise ValueError(f"unknown tool: {name}")
    try:
        return func(conn, **(args or {}))
    except TypeError as exc:
        raise ValueError(f"bad args for {name}: {exc}") from exc


def describe_tools() -> str:
    """把工具规格拼成提示词片段，供不支持 tool calling 的模型做 JSON 选择。"""
    lines = []
    for spec in TOOL_SPECS:
        args = ", ".join(f"{k}: {v}" for k, v in spec["args"].items()) or "无"
        lines.append(f"- {spec['name']}: {spec['description']}（参数：{args}）")
    return "\n".join(lines)
