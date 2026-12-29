from __future__ import annotations

import sqlite3
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import store
from .runtime import ChatFn

COMPOSER_PROMPT = (
    "你是个人知识库的写作助手。请根据下面的笔记写一份中文周复盘草稿，"
    "包含：本周主题（3 条以内）、已完成、未完成、下周建议。不要编造没有出现的事实。"
)


class ComposerState(TypedDict, total=False):
    notes: list[dict]
    draft: str


def _latest_notes(conn: sqlite3.Connection, limit: int = 30) -> list[dict]:
    rows = conn.execute(
        "SELECT id, title, substr(body, 1, 300) AS snippet FROM notes "
        "WHERE deleted_at IS NULL ORDER BY updated_at DESC, id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def _compose(state: ComposerState, chat_fn: ChatFn) -> ComposerState:
    notes = state.get("notes") or []
    lines = [f"- {n['title']}: {n.get('snippet') or ''}" for n in notes]
    messages = [
        {"role": "system", "content": COMPOSER_PROMPT},
        {"role": "user", "content": "\n".join(lines) or "（暂无笔记）"},
    ]
    return {"draft": chat_fn(messages)}


def _save(state: ComposerState, conn: sqlite3.Connection) -> ComposerState:
    store.save_brief(conn, "weekly", state.get("draft") or "")
    return {}


def build_composer_graph(conn: sqlite3.Connection, chat_fn: ChatFn):
    builder = StateGraph(ComposerState)
    builder.add_node("compose", lambda s: _compose(s, chat_fn))
    builder.add_node("save", lambda s: _save(s, conn))
    builder.add_edge(START, "compose")
    builder.add_edge("compose", "save")
    builder.add_edge("save", END)
    return builder.compile()


def compose_weekly(conn: sqlite3.Connection, chat_fn: ChatFn) -> ComposerState:
    graph = build_composer_graph(conn, chat_fn)
    return graph.invoke({"notes": _latest_notes(conn)})
