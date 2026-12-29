from __future__ import annotations

import sqlite3
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import store
from .runtime import ChatFn

BRIEF_PROMPT = (
    "你是个人知识库的播报助手。请把下面的事实整理成一段 150 字以内的中文每日简报，"
    "包含：昨日新增、今日待办、值得回看。只用给定事实，不要编造。"
)


class ProactiveState(TypedDict, total=False):
    facts: dict
    brief: str


def _collect(conn: sqlite3.Connection) -> dict:
    new_notes = conn.execute(
        "SELECT COUNT(*) AS c FROM notes WHERE deleted_at IS NULL AND created_at >= date('now', '-1 day')"
    ).fetchone()["c"]
    open_todos = conn.execute(
        "SELECT t.text, t.due FROM todos t JOIN notes n ON n.id = t.note_id "
        "WHERE n.deleted_at IS NULL AND t.done = 0 ORDER BY t.id LIMIT 5"
    ).fetchall()
    recent_titles = [
        r["title"]
        for r in conn.execute(
            "SELECT title FROM notes WHERE deleted_at IS NULL ORDER BY updated_at DESC LIMIT 3"
        )
    ]
    return {
        "new_notes": int(new_notes),
        "open_todos": [dict(r) for r in open_todos],
        "recent_titles": recent_titles,
    }


def _summarize(state: ProactiveState, chat_fn: ChatFn) -> ProactiveState:
    facts = state.get("facts") or {}
    lines = [
        f"昨日新增笔记：{facts.get('new_notes', 0)} 条",
        "今日待办：" + ("；".join(t["text"] for t in facts.get("open_todos", [])) or "无"),
        "最近笔记：" + ("；".join(facts.get("recent_titles", [])) or "无"),
    ]
    messages = [
        {"role": "system", "content": BRIEF_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]
    return {"brief": chat_fn(messages)}


def _save(state: ProactiveState, conn: sqlite3.Connection) -> ProactiveState:
    store.save_brief(conn, "daily", state.get("brief") or "")
    return {}


def build_proactive_graph(conn: sqlite3.Connection, chat_fn: ChatFn):
    builder = StateGraph(ProactiveState)
    builder.add_node("collect", lambda s: {"facts": _collect(conn)})
    builder.add_node("summarize", lambda s: _summarize(s, chat_fn))
    builder.add_node("save", lambda s: _save(s, conn))
    builder.add_edge(START, "collect")
    builder.add_edge("collect", "summarize")
    builder.add_edge("summarize", "save")
    builder.add_edge("save", END)
    return builder.compile()


def generate_daily_brief(conn: sqlite3.Connection, chat_fn: ChatFn) -> ProactiveState:
    graph = build_proactive_graph(conn, chat_fn)
    return graph.invoke({})
