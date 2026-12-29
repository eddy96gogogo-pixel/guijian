from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Callable

from pydantic import BaseModel, Field

from .capabilities import ModelError

ChatFn = Callable[[list[dict]], str]

SYSTEM_PROMPT = (
    "你是个人知识库的整理助手。请只返回 JSON，不要输出解释。"
    '格式：{"summary": "一句话摘要", "bullets": ["要点"], '
    '"tags": ["标签"], "todos": [{"text": "待办", "due": "时间或 null"}]}。'
    "要求：摘要不超过 60 字；bullets 不超过 5 条；todos 只抽取明确需要行动的事项，没有就返回空数组。"
)


class TodoItem(BaseModel):
    text: str
    due: str | None = None


class DeepNoteResult(BaseModel):
    summary: str = ""
    bullets: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    todos: list[TodoItem] = Field(default_factory=list)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def build_messages(title: str, body: str) -> list[dict]:
    content = f"标题：{title}\n\n正文：\n{body[:6000]}"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": content},
    ]


def parse_llm_json(text: str) -> DeepNoteResult:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelError(f"deep organize output is not JSON: {exc}") from exc
    return DeepNoteResult.model_validate(data)


def organize_note_deep(
    conn: sqlite3.Connection,
    note_id: int,
    chat_fn: ChatFn,
    *,
    model_name: str | None = None,
) -> DeepNoteResult:
    row = conn.execute(
        "SELECT title, body FROM notes WHERE id = ? AND deleted_at IS NULL", (note_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"note not found: {note_id}")

    try:
        raw = chat_fn(build_messages(row["title"], row["body"]))
        result = parse_llm_json(raw)
    except Exception:
        conn.execute("UPDATE notes SET deep_status = 'failed' WHERE id = ?", (note_id,))
        conn.commit()
        raise

    now = _now()
    conn.execute(
        """INSERT INTO note_derived (note_id, summary, bullets_json, tags_json, model, updated_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(note_id) DO UPDATE SET
               summary = excluded.summary,
               bullets_json = excluded.bullets_json,
               tags_json = excluded.tags_json,
               model = excluded.model,
               updated_at = excluded.updated_at""",
        (
            note_id,
            result.summary,
            json.dumps(result.bullets, ensure_ascii=False),
            json.dumps(result.tags, ensure_ascii=False),
            model_name,
            now,
        ),
    )
    conn.execute("DELETE FROM todos WHERE note_id = ?", (note_id,))
    conn.executemany(
        "INSERT INTO todos (note_id, text, due) VALUES (?, ?, ?)",
        [(note_id, t.text, t.due) for t in result.todos],
    )
    conn.execute("UPDATE notes SET deep_status = 'done' WHERE id = ?", (note_id,))
    conn.commit()
    return result
