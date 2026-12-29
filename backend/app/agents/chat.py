from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import TypedDict

from . import tools
from .runtime import ChatFn, call_chat, parse_json_object

MAX_TOOL_ROUNDS = 4

CHAT_SYSTEM = (
    "你是个人知识库的技术讨论助手。回答要基于事实，引用笔记时用 note_id 标注；"
    "不确定就直说不确定。"
)
NOTES_HINT = (
    "可用工具：\n" + tools.describe_tools() + "\n"
    "需要查资料时返回 JSON：{\"action\": \"tool\", \"tool\": \"工具名\", \"args\": {...}}；"
    "能回答时返回 JSON：{\"action\": \"answer\", \"answer\": \"...\", "
    "\"citations\": [{\"note_id\": 1, \"time\": null}]}。"
)


class _Msg(TypedDict):
    role: str
    content: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_conversation(conn: sqlite3.Connection, title: str = "新对话") -> int:
    cur = conn.execute(
        "INSERT INTO conversations (title, created_at, updated_at) VALUES (?, ?, ?)",
        (title, _now(), _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_conversations(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT id, title, created_at, updated_at FROM conversations ORDER BY updated_at DESC, id DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def delete_conversation(conn: sqlite3.Connection, conversation_id: int) -> bool:
    cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
    conn.commit()
    return cur.rowcount > 0


def list_messages(conn: sqlite3.Connection, conversation_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id, role, content, citations_json, created_at FROM messages "
        "WHERE conversation_id = ? ORDER BY id",
        (conversation_id,),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "role": r["role"],
            "content": r["content"],
            "citations": json.loads(r["citations_json"] or "[]"),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def append_message(
    conn: sqlite3.Connection,
    conversation_id: int,
    role: str,
    content: str,
    citations: list | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO messages (conversation_id, role, content, citations_json, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (conversation_id, role, content, json.dumps(citations or [], ensure_ascii=False), _now()),
    )
    conn.execute(
        "UPDATE conversations SET updated_at = ? WHERE id = ?", (_now(), conversation_id)
    )
    conn.commit()
    return int(cur.lastrowid)


def _normalize_history(msgs: list[dict]) -> list[dict]:
    """合并相邻同角色消息，并剔除旧版本遗留的「无法解析」占位回复。

    避免历史里出现连续 user 消息（会诱导模型不按 JSON 协议回答）。
    """
    out: list[dict] = []
    for m in msgs:
        role = str(m.get("role") or "user")
        content = str(m.get("content") or "").strip()
        if role == "assistant" and content.startswith("（模型输出无法解析"):
            continue
        if out and out[-1]["role"] == role:
            out[-1] = {"role": role, "content": out[-1]["content"] + "\n" + content}
        else:
            out.append({"role": role, "content": content})
    return out


def _history(conn: sqlite3.Connection, conversation_id: int, limit: int = 12) -> list[dict]:
    msgs = list_messages(conn, conversation_id)[-limit:]
    raw = [{"role": m["role"], "content": m["content"]} for m in msgs]
    return _normalize_history(raw)


def parse_json_lenient(text: str) -> dict | None:
    """先严格解析；失败时在文本里寻找可解析的 JSON 对象（容忍模型先输出散文再给 JSON）。"""
    if not isinstance(text, str):
        return None
    try:
        return parse_json_object(text)
    except Exception:  # noqa: BLE001
        pass
    decoder = json.JSONDecoder()
    idx = text.find("{")
    while idx != -1:
        try:
            obj, _end = decoder.raw_decode(text[idx:])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        idx = text.find("{", idx + 1)
    return None


def answer_in_conversation(
    conn: sqlite3.Connection,
    conversation_id: int,
    question: str,
    chat_fn: ChatFn,
    *,
    mode: str = "notes",
) -> dict:
    """非流式回答：notes 模式允许多轮 JSON 工具调用，free 模式直接回答。"""
    append_message(conn, conversation_id, "user", question)
    history = _history(conn, conversation_id)

    if mode == "free":
        messages = [{"role": "system", "content": CHAT_SYSTEM}] + history
        answer = chat_fn(messages)
        append_message(conn, conversation_id, "assistant", answer, [])
        return {"answer": answer, "citations": [], "tool_trace": []}

    trace: list[dict] = []
    citations: list = []
    answer = ""
    messages = [{"role": "system", "content": CHAT_SYSTEM + "\n" + NOTES_HINT}] + history
    for _ in range(MAX_TOOL_ROUNDS):
        raw = call_chat(chat_fn, messages, json_mode=True)
        decision = parse_json_lenient(raw)
        if decision is None:
            # 模型没有按 JSON 协议回答：降级为把原文当作普通回答
            answer = (raw or "").strip()
            citations = []
            break
        action = decision.get("action")
        if action == "answer":
            answer = str(decision.get("answer") or "")
            citations = list(decision.get("citations") or [])
            break
        if action != "tool":
            # 未知动作：同样降级为原文回答
            answer = (raw or "").strip()
            citations = []
            break
        name = str(decision.get("tool") or "")
        args = decision.get("args") or {}
        try:
            result = tools.execute(conn, name, args)
        except Exception as exc:  # noqa: BLE001
            result = {"error": str(exc)}
        trace.append({"tool": name, "args": args, "result": result})
        messages.append(
            {
                "role": "user",
                "content": "工具结果：" + json.dumps(result, ensure_ascii=False, default=str)[:2000],
            }
        )
    if not answer:
        answer = "（未能在限定步数内得出结论）"
    append_message(conn, conversation_id, "assistant", answer, citations)
    return {"answer": answer, "citations": citations, "tool_trace": trace}


def stream_answer(
    conn: sqlite3.Connection,
    conversation_id: int,
    question: str,
    stream_fn: ChatFn,
    *,
    mode: str = "notes",
) -> Iterator[str]:
    """流式回答（SSE 数据层）：先做工具轮（notes 模式），再按字切块输出最终文本。"""
    if mode == "notes":
        resolved = answer_in_conversation(conn, conversation_id, question, stream_fn, mode="notes")
        final_text = resolved["answer"]
    else:
        append_message(conn, conversation_id, "user", question)
        history = _history(conn, conversation_id)
        messages = [{"role": "system", "content": CHAT_SYSTEM}] + history
        final_text = stream_fn(messages)
        append_message(conn, conversation_id, "assistant", final_text, [])

    for ch in final_text:
        yield ch
