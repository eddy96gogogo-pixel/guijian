from __future__ import annotations

import sqlite3
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import store
from .runtime import ChatFn, parse_json_object

LIBRARIAN_PROMPT = (
    "你是个人知识库的管家。请把下面这些笔记归类成主题，只返回 JSON 对象："
    '{"topics": [{"name": "主题名", "summary": "一句话总结", "note_ids": [1, 2]}]}。'
    "每个主题至少 2 条笔记；主题名不超过 12 字。"
)


class LibrarianState(TypedDict, total=False):
    notes: list[dict]
    topics: list[dict]
    error: str


def _build_brief(conn: sqlite3.Connection, limit: int = 60) -> list[dict]:
    rows = conn.execute(
        "SELECT id, title, substr(body, 1, 200) AS snippet FROM notes "
        "WHERE deleted_at IS NULL ORDER BY updated_at DESC, id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def _build_prompt(notes: list[dict]) -> list[dict]:
    lines = [f"- id={n['id']} 标题={n['title']} 摘要={n.get('snippet') or ''}" for n in notes]
    return [
        {"role": "system", "content": LIBRARIAN_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def _cluster(state: LibrarianState, chat_fn: ChatFn) -> LibrarianState:
    notes = state.get("notes") or []
    if not notes:
        return {"topics": []}
    try:
        data = parse_json_object(chat_fn(_build_prompt(notes)))
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    topics = []
    valid_ids = {int(n["id"]) for n in notes}
    for t in data.get("topics") or []:
        ids = [int(i) for i in t.get("note_ids") or [] if int(i) in valid_ids]
        name = str(t.get("name") or "").strip()
        if name and ids:
            topics.append({"name": name, "summary": str(t.get("summary") or ""), "note_ids": ids})
    return {"topics": topics}


def _persist(state: LibrarianState, conn: sqlite3.Connection) -> LibrarianState:
    for t in state.get("topics") or []:
        store.save_topic(conn, t["name"], t["summary"], t["note_ids"])
    return {}


def build_librarian_graph(conn: sqlite3.Connection, chat_fn: ChatFn):
    builder = StateGraph(LibrarianState)
    builder.add_node("cluster", lambda s: _cluster(s, chat_fn))
    builder.add_node("persist", lambda s: _persist(s, conn))
    builder.add_edge(START, "cluster")
    builder.add_edge("cluster", "persist")
    builder.add_edge("persist", END)
    return builder.compile()


def rebuild_topics(conn: sqlite3.Connection, chat_fn: ChatFn) -> LibrarianState:
    graph = build_librarian_graph(conn, chat_fn)
    notes = _build_brief(conn)
    return graph.invoke({"notes": notes})
