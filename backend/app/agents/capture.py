from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from .. import repo, search
from ..capabilities import ModelError
from .runtime import ChatFn, parse_json_object

CAPTURE_PROMPT = (
    "你是个人知识库的整理助手。请只返回 JSON 对象，格式："
    '{"title": "标题", "summary": "一句话摘要", "bullets": ["要点"], '
    '"tags": ["标签"], "todos": [{"text": "待办", "due": "时间或 null"}]}。'
    "摘要不超过 60 字，bullets 不超过 5 条，todos 没有就返回空数组。"
)


class CaptureState(TypedDict, total=False):
    raw_text: str
    structured: dict[str, Any]
    related: list[dict]
    saved_note_id: int
    error: str


def _extract(state: CaptureState, chat_fn: ChatFn) -> CaptureState:
    messages = [
        {"role": "system", "content": CAPTURE_PROMPT},
        {"role": "user", "content": state["raw_text"][:6000]},
    ]
    try:
        data = parse_json_object(chat_fn(messages))
    except ModelError as exc:
        return {"error": str(exc)}
    return {"structured": data}


def _candidate_terms(raw: str) -> list[str]:
    """把整句拆成候选检索词：按标点切段，再取段首若干前缀（适配 trigram 至少 3 字）。"""
    terms: list[str] = []
    for seg in re.split(r"[，。！？、；：,.!?;:\s]+", raw):
        seg = seg.strip()
        if not seg:
            continue
        for candidate in (seg[:12], seg[:6], seg[:4], seg[:3]):
            if len(candidate) >= 3 and candidate not in terms:
                terms.append(candidate)
    return terms


def _link(state: CaptureState, conn: sqlite3.Connection) -> CaptureState:
    raw = state.get("raw_text", "")
    hits = []
    try:
        hits = search.keyword_search(conn, raw[:60], limit=3)
    except sqlite3.Error:
        hits = []
    if not hits:
        for term in _candidate_terms(raw):
            try:
                hits = search.keyword_search(conn, term, limit=3)
            except sqlite3.Error:
                hits = []
            if hits:
                break
    return {
        "related": [
            {"note_id": h.note_id, "snippet": h.snippet, "score": h.score} for h in hits
        ]
    }


def _persist(state: CaptureState, conn: sqlite3.Connection) -> CaptureState:
    structured = state.get("structured") or {}
    source_id = repo.upsert_source(conn, "capture", "capture")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    title = str(structured.get("title") or "未命名笔记")
    body = state.get("raw_text", "")
    cur = conn.execute(
        """INSERT INTO notes (source_id, rel_path, file_hash, title, note_type, body,
               word_count, file_mtime, created_at, updated_at, deep_status)
           VALUES (?, ?, ?, ?, 'capture', ?, ?, ?, ?, ?, 'done')""",
        (
            source_id,
            f"capture/{now}.md",
            now,
            title,
            body,
            len(body),
            time.time(),
            now,
            now,
        ),
    )
    note_id = int(cur.lastrowid)
    conn.execute(
        """INSERT INTO note_derived (note_id, summary, bullets_json, tags_json, model, updated_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(note_id) DO UPDATE SET summary = excluded.summary,
               bullets_json = excluded.bullets_json, tags_json = excluded.tags_json,
               updated_at = excluded.updated_at""",
        (
            note_id,
            str(structured.get("summary") or ""),
            json.dumps(structured.get("bullets") or [], ensure_ascii=False),
            json.dumps(structured.get("tags") or [], ensure_ascii=False),
            None,
            now,
        ),
    )
    for todo in structured.get("todos") or []:
        text = str(todo.get("text") or "").strip()
        if text:
            conn.execute(
                "INSERT INTO todos (note_id, text, due) VALUES (?, ?, ?)",
                (note_id, text, todo.get("due")),
            )
    conn.commit()
    return {"saved_note_id": note_id}


def _route_after_extract(state: CaptureState) -> str:
    return "end" if state.get("error") else "link"


def build_capture_graph(conn: sqlite3.Connection, chat_fn: ChatFn):
    builder = StateGraph(CaptureState)
    builder.add_node("extract", lambda s: _extract(s, chat_fn))
    builder.add_node("link", lambda s: _link(s, conn))
    builder.add_node("persist", lambda s: _persist(s, conn))
    builder.add_edge(START, "extract")
    builder.add_conditional_edges("extract", _route_after_extract, {"end": END, "link": "link"})
    builder.add_edge("link", "persist")
    builder.add_edge("persist", END)
    return builder.compile()


def run_capture(
    conn: sqlite3.Connection, raw_text: str, chat_fn: ChatFn
) -> CaptureState:
    graph = build_capture_graph(conn, chat_fn)
    return graph.invoke({"raw_text": raw_text})
