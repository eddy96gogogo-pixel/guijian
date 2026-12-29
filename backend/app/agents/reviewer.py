from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .. import search
from .runtime import ChatFn, parse_json_object

TECH_TAGS = {
    "代码", "算法", "后端", "前端", "数据库", "网络", "系统", "运维", "架构",
    "ai", "aiops", "python", "java", "go", "sql", "linux", "rust", "typescript",
}
CODE_BLOCK_RE = re.compile(r"```")

REVIEW_PROMPT = (
    "你是技术笔记的审查助手。请根据给定的笔记正文和检索到的相关笔记片段，"
    "找出笔记中的漏洞（gap）、错误（error）和缺失知识点（missing）。"
    "只返回 JSON 对象：{\"findings\": [{\"kind\": \"gap|error|missing\", "
    "\"severity\": \"high|medium|low\", \"title\": \"一句话问题\", "
    "\"detail\": \"说明与理由\", \"suggestion\": \"修正或补充建议\", "
    "\"evidence_note_ids\": [引用到的相关笔记 id]}]}。"
    "没有发现就返回 {\"findings\": []}。不要编造引用。"
)


class ReviewState(TypedDict, total=False):
    note_id: int
    title: str
    body: str
    concepts: list[str]
    related: list[dict]
    findings: list[dict]
    error: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_tech_note(conn: sqlite3.Connection, note_id: int) -> bool:
    row = conn.execute(
        "SELECT body, tags_json, note_type FROM notes WHERE id = ?", (note_id,)
    ).fetchone()
    if row is None:
        return False
    manual = conn.execute(
        "SELECT value FROM app_state WHERE key = ?", (f"tech_note:{note_id}",)
    ).fetchone()
    if manual is not None and manual["value"] == "1":
        return True
    if CODE_BLOCK_RE.search(row["body"] or ""):
        return True
    tags = set(json.loads(row["tags_json"] or "[]"))
    if tags & TECH_TAGS:
        return True
    return False


def mark_tech_note(conn: sqlite3.Connection, note_id: int, is_tech: bool = True) -> None:
    conn.execute(
        "INSERT INTO app_state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (f"tech_note:{note_id}", "1" if is_tech else "0"),
    )
    conn.commit()


def extract_concepts(title: str, body: str, limit: int = 12) -> list[str]:
    """规则抽概念：标题词 + 文中的英文术语 / 中文术语（简单分词，够用）。"""
    text = f"{title}\n{body}"
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_+-]{2,}|[\u4e00-\u9fff]{2,8}", text)
    stop = {"这个", "那个", "我们", "可以", "就是", "如果", "所以", "因为", "但是", "然后"}
    seen: list[str] = []
    for t in tokens:
        t = t.strip()
        if t in stop or t in seen:
            continue
        seen.append(t)
        if len(seen) >= limit:
            break
    return seen


def _load(state: ReviewState, conn: sqlite3.Connection) -> ReviewState:
    row = conn.execute(
        "SELECT title, body FROM notes WHERE id = ? AND deleted_at IS NULL", (state["note_id"],)
    ).fetchone()
    if row is None:
        return {"error": "note not found"}
    return {"title": row["title"], "body": row["body"]}


def _retrieve(state: ReviewState, conn: sqlite3.Connection) -> ReviewState:
    concepts = extract_concepts(state.get("title", ""), state.get("body", ""))
    related: list[dict] = []
    seen_chunks = set()
    for concept in concepts:
        try:
            hits = search.keyword_search(conn, concept, limit=3)
        except sqlite3.Error:
            hits = []
        for h in hits:
            if h.chunk_id in seen_chunks or h.note_id == state["note_id"]:
                continue
            seen_chunks.add(h.chunk_id)
            related.append(
                {"note_id": h.note_id, "chunk_id": h.chunk_id, "snippet": h.snippet, "heading": h.heading}
            )
            if len(related) >= 8:
                break
        if len(related) >= 8:
            break
    return {"concepts": concepts, "related": related}


def _build_messages(state: ReviewState) -> list[dict]:
    related_lines = [
        f"- note_id={r['note_id']} 片段：{r['snippet']}" for r in state.get("related") or []
    ] or ["（无）"]
    user = (
        f"笔记标题：{state.get('title', '')}\n\n笔记正文：\n{state.get('body', '')[:6000]}\n\n"
        f"检索到的相关笔记片段：\n" + "\n".join(related_lines)
    )
    return [
        {"role": "system", "content": REVIEW_PROMPT},
        {"role": "user", "content": user},
    ]


def _review(state: ReviewState, chat_fn: ChatFn) -> ReviewState:
    try:
        data = parse_json_object(chat_fn(_build_messages(state)))
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    related_ids = {int(r["note_id"]) for r in state.get("related") or []}
    findings: list[dict] = []
    for f in data.get("findings") or []:
        kind = str(f.get("kind") or "").strip()
        if kind not in {"gap", "error", "missing"}:
            continue
        evidence_ids = [int(i) for i in f.get("evidence_note_ids") or [] if int(i) in related_ids]
        evidence = [
            {
                "source": "local_note",
                "note_id": r["note_id"],
                "chunk_id": r["chunk_id"],
                "snippet": r["snippet"],
            }
            for r in state.get("related") or []
            if int(r["note_id"]) in evidence_ids
        ]
        findings.append(
            {
                "kind": kind,
                "severity": str(f.get("severity") or "medium"),
                "title": str(f.get("title") or "").strip() or "未命名问题",
                "detail": str(f.get("detail") or ""),
                "suggestion": str(f.get("suggestion") or ""),
                "evidence": evidence,
                "needs_review": 0 if evidence else 1,
            }
        )
    return {"findings": findings}


def _persist(state: ReviewState, conn: sqlite3.Connection) -> ReviewState:
    note_id = state["note_id"]
    conn.execute(
        "DELETE FROM review_findings WHERE note_id = ? AND status = 'open'", (note_id,)
    )
    now = _now()
    for f in state.get("findings") or []:
        conn.execute(
            """INSERT INTO review_findings (note_id, kind, severity, title, detail, suggestion,
                   evidence_json, needs_review, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)""",
            (
                note_id,
                f["kind"],
                f["severity"],
                f["title"],
                f.get("detail", ""),
                f.get("suggestion", ""),
                json.dumps(f.get("evidence", []), ensure_ascii=False),
                f.get("needs_review", 1),
                now,
            ),
        )
    conn.commit()
    return {}


def _route(state: ReviewState) -> str:
    return "end" if state.get("error") else "retrieve"


def build_reviewer_graph(conn: sqlite3.Connection, chat_fn: ChatFn):
    builder = StateGraph(ReviewState)
    builder.add_node("load", lambda s: _load(s, conn))
    builder.add_node("retrieve", lambda s: _retrieve(s, conn))
    builder.add_node("review", lambda s: _review(s, chat_fn))
    builder.add_node("persist", lambda s: _persist(s, conn))
    builder.add_edge(START, "load")
    builder.add_conditional_edges("load", _route, {"retrieve": "retrieve", "end": END})
    builder.add_edge("retrieve", "review")
    builder.add_edge("review", "persist")
    builder.add_edge("persist", END)
    return builder.compile()


def review_note(conn: sqlite3.Connection, note_id: int, chat_fn: ChatFn) -> ReviewState:
    graph = build_reviewer_graph(conn, chat_fn)
    return graph.invoke({"note_id": note_id})
