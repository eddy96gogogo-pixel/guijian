# 06 · LangGraph Agent 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法跟踪进度。
> **注意：不执行 `git init`，不提交代码。**

**目标：** 用 LangGraph 实现五个 Agent（Capture / Query / Librarian / Composer / Proactive）与人工守门，并提供 `POST /api/ask` 等接口。

**架构：** 迁移 `006_agents.sql` 建 `agent_runs / approvals / topics / note_topics / briefs`；`agents/runtime.py` 把五类 `StateGraph` 编译为可执行图，`chat_fn` 以参数注入（真实实现来自 `langchain-openai`，测试用假函数，不联网）；`agents/tools.py` 提供查询工具；`agents/capture.py`、`agents/query.py`、`agents/librarian.py`、`agents/composer.py`、`agents/proactive.py` 各自实现一张图；`agents/approvals.py` 管理写操作审批；`api_agents.py` 暴露接口。

**技术栈：** `langgraph` + `langchain-core` + `langchain-openai` + Pydantic + FastAPI + pytest。在 `backend/pyproject.toml` 增加这三个依赖：

```toml
dependencies = [
    "fastapi>=0.115",
    "uvicorn>=0.30",
    "pyyaml>=6.0",
    "httpx>=0.27",
    "python-multipart>=0.0.9",
    "langgraph>=0.2.60",
    "langchain-core>=0.3.25",
    "langchain-openai>=0.2.14",
]
```

**关键设计：**
- 工具选择与结构化输出一律走「提示词 + JSON 解析」，不依赖模型的 tool calling 能力——本地 4B 模型、云 API 都能跑；探测到支持 tool calling 时是可选的优化，不是必需品。
- `chat_fn` 签名统一为 `Callable[[list[dict]], str]`，来自 `runtime.build_chat_fn(config)`；测试注入假函数。
- 写操作（建主题页、合并、改写）先写 `approvals` 表为 `pending`，人工批准后再执行，可撤销。

**前置：** 计划 01~05 已完成。

---

## 文件结构

```
backend/
  migrations/
    006_agents.sql         # agent_runs / approvals / topics / note_topics / briefs
  app/
    agents/
      __init__.py
      store.py             # agent_runs / topics / briefs / approvals 读写
      runtime.py           # build_chat_fn(config) + 统一提示词辅助
      tools.py             # search_notes / read_note / get_transcript / list_todos
      capture.py           # CaptureAgent 图
      query.py             # QueryAgent 图（工具循环）
      librarian.py         # LibrarianAgent 图（主题）
      composer.py          # ComposerAgent 图（周报）
      proactive.py         # ProactiveAgent 图（简报）
      approvals.py         # 人工守门
    api_agents.py          # /api/ask、/api/topics、/api/briefs、/api/approvals
    main.py                # 修改：注册路由
  tests/
    test_agent_store.py
    test_agent_tools.py
    test_agent_capture.py
    test_agent_query.py
    test_agent_librarian.py
    test_agent_composer_proactive.py
    test_agent_approvals.py
    test_api_agents.py
```

---

## 任务 1：迁移与 Agent 存储

**文件：**
- 创建：`backend/migrations/006_agents.sql`
- 创建：`backend/app/agents/__init__.py`（空文件）
- 创建：`backend/app/agents/store.py`
- 测试：`backend/tests/test_agent_store.py`

- [ ] **步骤 1：创建 `backend/migrations/006_agents.sql`**

```sql
CREATE TABLE IF NOT EXISTS agent_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent TEXT NOT NULL,
  input_json TEXT NOT NULL DEFAULT '{}',
  output_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'running',
  error TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  action TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  decided_at TEXT
);

CREATE TABLE IF NOT EXISTS topics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  summary TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS note_topics (
  topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  PRIMARY KEY (topic_id, note_id)
);

CREATE TABLE IF NOT EXISTS briefs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_runs_agent ON agent_runs(agent);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status);
```

- [ ] **步骤 2：创建 `backend/app/agents/store.py`**

```python
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def start_run(conn: sqlite3.Connection, agent: str, payload: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO agent_runs (agent, input_json, status, created_at) "
        "VALUES (?, ?, 'running', ?)",
        (agent, json.dumps(payload or {}, ensure_ascii=False), _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    status: str,
    output: Any = None,
    error: str | None = None,
) -> None:
    conn.execute(
        "UPDATE agent_runs SET status = ?, output_json = ?, error = ?, finished_at = ? "
        "WHERE id = ?",
        (
            status,
            json.dumps(output if output is not None else {}, ensure_ascii=False, default=str),
            error,
            _now(),
            run_id,
        ),
    )
    conn.commit()


def list_runs(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    rows = conn.execute(
        "SELECT id, agent, status, error, created_at, finished_at "
        "FROM agent_runs ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def save_topic(
    conn: sqlite3.Connection,
    name: str,
    summary: str,
    note_ids: list[int],
) -> int:
    now = _now()
    conn.execute(
        "INSERT INTO topics (name, summary, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(name) DO UPDATE SET summary = excluded.summary, updated_at = excluded.updated_at",
        (name, summary, now),
    )
    row = conn.execute("SELECT id FROM topics WHERE name = ?", (name,)).fetchone()
    topic_id = int(row["id"])
    conn.execute("DELETE FROM note_topics WHERE topic_id = ?", (topic_id,))
    conn.executemany(
        "INSERT OR IGNORE INTO note_topics (topic_id, note_id) VALUES (?, ?)",
        [(topic_id, nid) for nid in note_ids],
    )
    conn.commit()
    return topic_id


def list_topics(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, name, summary, updated_at FROM topics ORDER BY id").fetchall()
    result = []
    for r in rows:
        note_ids = [
            int(n["note_id"])
            for n in conn.execute(
                "SELECT note_id FROM note_topics WHERE topic_id = ? ORDER BY note_id",
                (r["id"],),
            )
        ]
        result.append(
            {"id": r["id"], "name": r["name"], "summary": r["summary"], "note_ids": note_ids}
        )
    return result


def save_brief(conn: sqlite3.Connection, kind: str, content: str) -> int:
    cur = conn.execute(
        "INSERT INTO briefs (kind, content, created_at) VALUES (?, ?, ?)",
        (kind, content, _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def latest_brief(conn: sqlite3.Connection, kind: str) -> dict | None:
    row = conn.execute(
        "SELECT id, kind, content, created_at FROM briefs WHERE kind = ? ORDER BY id DESC LIMIT 1",
        (kind,),
    ).fetchone()
    return dict(row) if row else None
```

- [ ] **步骤 3：编写 `backend/tests/test_agent_store.py`**

```python
from app import db
from app.agents import store


def _conn(tmp_path):
    conn = db.connect(tmp_path / "s.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, word_count,
               file_mtime, updated_at)
           VALUES (1, 1, 'a.md', 'h', 'A', 0, 0, 'now'), (2, 1, 'b.md', 'h2', 'B', 0, 0, 'now')"""
    )
    conn.commit()
    return conn


def test_run_lifecycle(tmp_path):
    conn = _conn(tmp_path)
    run_id = store.start_run(conn, "capture", {"text": "hello"})
    store.finish_run(conn, run_id, status="done", output={"ok": True})

    runs = store.list_runs(conn)
    assert runs[0]["agent"] == "capture"
    assert runs[0]["status"] == "done"


def test_topic_save_and_list_with_notes(tmp_path):
    conn = _conn(tmp_path)
    topic_id = store.save_topic(conn, "上线", "上线前准备", [1, 2])

    topics = store.list_topics(conn)
    assert topics[0]["id"] == topic_id
    assert topics[0]["name"] == "上线"
    assert topics[0]["note_ids"] == [1, 2]


def test_topic_upsert_replaces_notes(tmp_path):
    conn = _conn(tmp_path)
    store.save_topic(conn, "上线", "旧", [1, 2])
    store.save_topic(conn, "上线", "新", [1])
    topic = store.list_topics(conn)[0]
    assert topic["summary"] == "新"
    assert topic["note_ids"] == [1]


def test_brief_latest(tmp_path):
    conn = _conn(tmp_path)
    store.save_brief(conn, "daily", "第一版")
    store.save_brief(conn, "daily", "第二版")
    assert store.latest_brief(conn, "daily")["content"] == "第二版"
    assert store.latest_brief(conn, "weekly") is None
```

- [ ] **步骤 4：运行测试**

运行：
```bash
cd backend && uv sync && uv run pytest tests/test_agent_store.py -v
```
预期：4 个测试 PASS。

---

## 任务 2：查询工具

**文件：**
- 创建：`backend/app/agents/tools.py`
- 测试：`backend/tests/test_agent_tools.py`

**工具清单（JSON 可调用）：** `search_notes`、`read_note`、`get_transcript`、`list_todos`。

- [ ] **步骤 1：创建 `backend/app/agents/tools.py`**

```python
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
```

- [ ] **步骤 2：编写 `backend/tests/test_agent_tools.py`**

```python
import pytest

from app import db, indexing, repo
from app.agents import tools
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n支付回调重试还没验证。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def test_search_notes_returns_title_and_snippet(tmp_path):
    conn = _conn(tmp_path)
    hits = tools.search_notes(conn, "支付回调")
    assert len(hits) == 1
    assert hits[0]["title"] == "上线计划"
    assert "支付回调" in hits[0]["snippet"]


def test_read_note_and_missing(tmp_path):
    conn = _conn(tmp_path)
    note_id = conn.execute("SELECT id FROM notes LIMIT 1").fetchone()["id"]
    note = tools.read_note(conn, note_id)
    assert note["title"] == "上线计划"
    assert note["summary"] is None
    assert tools.read_note(conn, 9999) is None


def test_list_todos_and_transcript(tmp_path):
    conn = _conn(tmp_path)
    note_id = conn.execute("SELECT id FROM notes LIMIT 1").fetchone()["id"]
    conn.execute("INSERT INTO todos (note_id, text, due) VALUES (?, '验证重试', '明天')", (note_id,))
    conn.commit()
    assert tools.list_todos(conn)[0]["text"] == "验证重试"
    assert tools.get_transcript(conn, note_id) == []


def test_execute_dispatch_and_errors(tmp_path):
    conn = _conn(tmp_path)
    assert tools.execute(conn, "list_todos") == []
    with pytest.raises(ValueError):
        tools.execute(conn, "nope")
    with pytest.raises(ValueError):
        tools.execute(conn, "read_note", {"bad": 1})


def test_describe_tools_mentions_all_names():
    desc = tools.describe_tools()
    for name in ("search_notes", "read_note", "get_transcript", "list_todos"):
        assert name in desc
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_agent_tools.py -v
```
预期：5 个测试 PASS。

---

## 任务 3：LangGraph 运行时与 CaptureAgent

**文件：**
- 创建：`backend/app/agents/runtime.py`
- 创建：`backend/app/agents/capture.py`
- 测试：`backend/tests/test_agent_capture.py`

- [ ] **步骤 1：创建 `backend/app/agents/runtime.py`**

```python
from __future__ import annotations

import json
from typing import Any, Callable

from ..capabilities import ModelConfig, ModelError

ChatFn = Callable[[list[dict]], str]


def build_chat_fn(config: ModelConfig) -> ChatFn:
    """把 ModelConfig 包成 chat_fn(messages) -> str。

    - openai_compat / cloud：走 langchain-openai 的 ChatOpenAI（base_url 指向云 API、
      Ollama、vLLM 或 llama-server）
    - builtin_local：由调用方先启动 llama-server，再把它的 base_url 填进 config
    """
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI

    if not config.base_url:
        raise ModelError("base_url is required to build chat model")

    llm = ChatOpenAI(
        base_url=config.base_url,
        api_key=config.api_key or "not-needed",
        model=config.model or "local",
        temperature=float(config.options.get("temperature", 0.2)),
    )

    def chat_fn(messages: list[dict]) -> str:
        lc_messages = []
        for m in messages:
            if m["role"] == "system":
                lc_messages.append(SystemMessage(content=m["content"]))
            else:
                lc_messages.append(HumanMessage(content=m["content"]))
        response = llm.invoke(lc_messages)
        content = response.content
        return content if isinstance(content, str) else str(content)

    return chat_fn


def parse_json_object(text: str) -> dict[str, Any]:
    """从模型输出中提取 JSON 对象；容忍 ```json 代码块包裹。"""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:]
        stripped = stripped.strip()
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ModelError(f"model did not return valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ModelError("model JSON must be an object")
    return data
```

- [ ] **步骤 2：创建 `backend/app/agents/capture.py`**

```python
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from .. import search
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


def _link(state: CaptureState, conn: sqlite3.Connection) -> CaptureState:
    raw = state.get("raw_text", "")
    try:
        hits = search.keyword_search(conn, raw[:60], limit=3)
    except sqlite3.Error:
        hits = []
    return {
        "related": [
            {"note_id": h.note_id, "snippet": h.snippet, "score": h.score} for h in hits
        ]
    }


def _persist(state: CaptureState, conn: sqlite3.Connection) -> CaptureState:
    structured = state.get("structured") or {}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    title = str(structured.get("title") or "未命名笔记")
    body = state.get("raw_text", "")
    cur = conn.execute(
        """INSERT INTO notes (source_id, rel_path, file_hash, title, note_type, body,
               word_count, file_mtime, created_at, updated_at, deep_status)
           VALUES (1, ?, ?, ?, 'capture', ?, ?, ?, ?, ?, 'done')""",
        (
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
```

- [ ] **步骤 3：编写 `backend/tests/test_agent_capture.py`**

```python
import json

from app import db, indexing, repo
from app.agents.capture import build_capture_graph, run_capture
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "c.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "old.md").write_text("# 11 月发布复盘\n\n支付回调重试只测了成功路径。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    conn.commit()
    return conn


def _fake_chat(messages):
    return json.dumps(
        {
            "title": "上线前的风险",
            "summary": "上线前有两个风险要确认",
            "bullets": ["支付回调未验证", "灰度名单未定"],
            "tags": ["上线", "风险"],
            "todos": [{"text": "验证支付回调重试", "due": "明天"}],
        },
        ensure_ascii=False,
    )


def test_capture_graph_saves_note_derived_todos(tmp_path):
    conn = _conn(tmp_path)

    state = run_capture(conn, "下周要上线，支付回调重试还没验证，灰度名单也没定", _fake_chat)

    assert state["error"] == "" or "error" not in state
    assert state["saved_note_id"] > 0
    row = conn.execute("SELECT title, note_type FROM notes WHERE id = ?", (state["saved_note_id"],)).fetchone()
    assert row["title"] == "上线前的风险"
    assert row["note_type"] == "capture"

    derived = conn.execute("SELECT * FROM note_derived WHERE note_id = ?", (state["saved_note_id"],)).fetchone()
    assert derived["summary"] == "上线前有两个风险要确认"
    assert json.loads(derived["tags_json"]) == ["上线", "风险"]

    todos = conn.execute("SELECT text, due FROM todos WHERE note_id = ?", (state["saved_note_id"],)).fetchall()
    assert [(t["text"], t["due"]) for t in todos] == [("验证支付回调重试", "明天")]


def test_capture_graph_links_related_notes(tmp_path):
    conn = _conn(tmp_path)
    state = run_capture(conn, "支付回调重试只测了成功路径，这次要补上", _fake_chat)
    assert state["related"]
    assert any("支付回调" in r["snippet"] for r in state["related"])


def test_capture_graph_reports_error_on_bad_json(tmp_path):
    conn = _conn(tmp_path)
    state = run_capture(conn, "随便说说", lambda msgs: "not json")
    assert "error" in state and state["error"]
    assert "saved_note_id" not in state


def test_capture_graph_handles_code_fenced_json(tmp_path):
    conn = _conn(tmp_path)

    def chat(msgs):
        return "```json\n" + json.dumps({"title": "T", "summary": "S"}) + "\n```"

    state = run_capture(conn, "内容", chat)
    assert state["saved_note_id"] > 0
```

- [ ] **步骤 4：运行测试**

运行：
```bash
cd backend && uv sync && uv run pytest tests/test_agent_capture.py -v
```
预期：4 个测试 PASS。

---

## 任务 4：QueryAgent（工具循环 + 引用）

**文件：**
- 创建：`backend/app/agents/query.py`
- 测试：`backend/tests/test_agent_query.py`

- [ ] **步骤 1：创建 `backend/app/agents/query.py`**

```python
from __future__ import annotations

import json
import sqlite3
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from . import tools
from .runtime import ChatFn, parse_json_object

MAX_ITERATIONS = 4

PLANNER_PROMPT = (
    "你是一个个人知识库的问答助手。你可以调用下面的工具：\n"
    + tools.describe_tools()
    + "\n\n每一轮只返回一个 JSON 对象：\n"
    '- 需要查资料时：{"action": "tool", "tool": "工具名", "args": {...}}\n'
    '- 能回答时：{"action": "answer", "answer": "回答文本", "citations": [{"note_id": 1, "time": "0:07" 或 null}]}\n'
    "最多调用 4 轮工具；回答要基于工具返回的内容，不确定就说明不确定。"
)


class QueryState(TypedDict, total=False):
    question: str
    history: list[dict]
    iterations: int
    answer: str
    citations: list[dict]
    tool_trace: list[dict]
    error: str


def _format_history(state: QueryState) -> str:
    lines = []
    for step in state.get("tool_trace") or []:
        lines.append(f"调用 {step['tool']}({json.dumps(step['args'], ensure_ascii=False)}) → {step['result']}")
    return "\n".join(lines)


def _plan(state: QueryState, chat_fn: ChatFn) -> QueryState:
    history = _format_history(state)
    messages = [
        {"role": "system", "content": PLANNER_PROMPT},
        {
            "role": "user",
            "content": f"问题：{state['question']}\n\n已有工具结果：\n{history or '（无）'}",
        },
    ]
    try:
        decision = parse_json_object(chat_fn(messages))
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}

    action = decision.get("action")
    if action == "answer":
        return {
            "answer": str(decision.get("answer") or ""),
            "citations": list(decision.get("citations") or []),
        }
    if action == "tool":
        return {
            "tool_trace": [
                *(state.get("tool_trace") or []),
                {
                    "tool": decision.get("tool"),
                    "args": decision.get("args") or {},
                    "result": "__PENDING__",
                    "decision": decision,
                },
            ],
            "iterations": int(state.get("iterations") or 0) + 1,
        }
    return {"error": f"unexpected action: {action}"}


def _execute_tools(state: QueryState, conn: sqlite3.Connection) -> QueryState:
    trace = list(state.get("tool_trace") or [])
    last = trace[-1]
    try:
        result = tools.execute(conn, last["tool"], last["args"])
    except Exception as exc:  # noqa: BLE001
        result = {"error": str(exc)}
    last["result"] = json.dumps(result, ensure_ascii=False, default=str)[:2000]
    last.pop("decision", None)
    return {"tool_trace": trace}


def _route(state: QueryState) -> str:
    if state.get("error"):
        return "end"
    if state.get("answer"):
        return "end"
    if state.get("iterations", 0) > MAX_ITERATIONS:
        return "end"
    return "tools"


def build_query_graph(conn: sqlite3.Connection, chat_fn: ChatFn):
    builder = StateGraph(QueryState)
    builder.add_node("plan", lambda s: _plan(s, chat_fn))
    builder.add_node("tools", lambda s: _execute_tools(s, conn))
    builder.add_edge(START, "plan")
    builder.add_conditional_edges("plan", _route, {"tools": "tools", "end": "finish"})
    builder.add_edge("tools", "plan")
    builder.add_node("finish", lambda s: s)
    builder.add_edge("finish", END)
    return builder.compile()


def answer_question(
    conn: sqlite3.Connection, question: str, chat_fn: ChatFn
) -> QueryState:
    graph = build_query_graph(conn, chat_fn)
    state = graph.invoke({"question": question, "iterations": 0})
    if not state.get("answer") and not state.get("error"):
        state["answer"] = "（未能在限定步数内得出结论）"
    return state
```

- [ ] **步骤 2：编写 `backend/tests/test_agent_query.py`**

```python
import json

from app import db, indexing, repo
from app.agents.query import answer_question
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "q.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n支付回调重试还没验证，灰度名单周五前定。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def test_query_agent_calls_tool_then_answers(tmp_path):
    conn = _conn(tmp_path)
    calls = {"n": 0}

    def chat(msgs):
        calls["n"] += 1
        if calls["n"] == 1:
            return json.dumps({"action": "tool", "tool": "search_notes", "args": {"query": "支付回调"}})
        return json.dumps(
            {
                "action": "answer",
                "answer": "支付回调重试还没验证。",
                "citations": [{"note_id": 1, "time": None}],
            },
            ensure_ascii=False,
        )

    state = answer_question(conn, "支付回调最近怎么样？", chat)

    assert state["answer"] == "支付回调重试还没验证。"
    assert state["citations"] == [{"note_id": 1, "time": None}]
    assert len(state["tool_trace"]) == 1
    assert "支付回调" in state["tool_trace"][0]["result"]


def test_query_agent_respects_max_iterations(tmp_path):
    conn = _conn(tmp_path)
    calls = {"n": 0}

    def chat(msgs):
        calls["n"] += 1
        return json.dumps({"action": "tool", "tool": "list_todos", "args": {}})

    state = answer_question(conn, "一直查", chat)

    assert calls["n"] == 5           # 4 轮工具 + 第 5 轮 plan 触发上限判断
    assert "未能在限定步数内得出结论" in state["answer"]


def test_query_agent_handles_bad_json(tmp_path):
    conn = _conn(tmp_path)
    state = answer_question(conn, "q", lambda msgs: "oops")
    assert state["error"]


def test_query_agent_handles_tool_error(tmp_path):
    conn = _conn(tmp_path)
    calls = {"n": 0}

    def chat(msgs):
        calls["n"] += 1
        if calls["n"] == 1:
            return json.dumps({"action": "tool", "tool": "nope", "args": {}})
        return json.dumps({"action": "answer", "answer": "查不到", "citations": []})

    state = answer_question(conn, "q", chat)
    assert "unknown tool" in state["tool_trace"][0]["result"]
    assert state["answer"] == "查不到"
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_agent_query.py -v
```
预期：4 个测试 PASS。

---

## 任务 5：Librarian / Composer / Proactive 三张图

**文件：**
- 创建：`backend/app/agents/librarian.py`
- 创建：`backend/app/agents/composer.py`
- 创建：`backend/app/agents/proactive.py`
- 测试：`backend/tests/test_agent_librarian.py`
- 测试：`backend/tests/test_agent_composer_proactive.py`

- [ ] **步骤 1：创建 `backend/app/agents/librarian.py`**

```python
from __future__ import annotations

import json
import sqlite3
from typing import Any, TypedDict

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
```

- [ ] **步骤 2：创建 `backend/app/agents/composer.py`**

```python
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
```

- [ ] **步骤 3：创建 `backend/app/agents/proactive.py`**

```python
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
```

- [ ] **步骤 4：编写 `backend/tests/test_agent_librarian.py`**

```python
import json

from app import db
from app.agents import store
from app.agents.librarian import rebuild_topics


def _conn(tmp_path):
    conn = db.connect(tmp_path / "l.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    for i in (1, 2, 3):
        conn.execute(
            """INSERT INTO notes (id, source_id, rel_path, file_hash, title, body, word_count,
                   file_mtime, updated_at)
               VALUES (?, 1, ?, ?, ?, ?, 10, 0, 'now')""",
            (i, f"{i}.md", f"h{i}", f"笔记{i}", "支付回调重试还没验证" if i < 3 else "天气不错"),
        )
    conn.commit()
    return conn


def test_librarian_persists_topics(tmp_path):
    conn = _conn(tmp_path)

    def chat(msgs):
        return json.dumps(
            {"topics": [{"name": "上线", "summary": "上线准备", "note_ids": [1, 2, 99]}]},
            ensure_ascii=False,
        )

    state = rebuild_topics(conn, chat)

    assert state["topics"][0]["note_ids"] == [1, 2]   # 99 不在输入集合，被过滤
    topics = store.list_topics(conn)
    assert topics[0]["name"] == "上线"
    assert topics[0]["note_ids"] == [1, 2]


def test_librarian_handles_empty_library(tmp_path):
    conn = db.connect(tmp_path / "e.db")
    db.run_migrations(conn)
    state = rebuild_topics(conn, lambda msgs: "{}")
    assert state["topics"] == []


def test_librarian_records_error_on_bad_json(tmp_path):
    conn = _conn(tmp_path)
    state = rebuild_topics(conn, lambda msgs: "oops")
    assert state["error"]
```

```python
# backend/tests/test_agent_composer_proactive.py
from app import db
from app.agents import store
from app.agents.composer import compose_weekly
from app.agents.proactive import generate_daily_brief


def _conn(tmp_path):
    conn = db.connect(tmp_path / "p.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, body, word_count,
               file_mtime, created_at, updated_at)
           VALUES (1, 1, 'a.md', 'h', '上线计划', '支付回调重试还没验证', 10, 0,
               datetime('now'), 'now')"""
    )
    conn.execute("INSERT INTO todos (note_id, text, due) VALUES (1, '验证支付回调', '明天')")
    conn.commit()
    return conn


def test_composer_saves_weekly_draft(tmp_path):
    conn = _conn(tmp_path)
    state = compose_weekly(conn, lambda msgs: "# 本周复盘\n已完成……")
    assert "本周复盘" in state["draft"]
    assert store.latest_brief(conn, "weekly")["content"].startswith("# 本周复盘")


def test_proactive_generates_daily_brief_from_facts(tmp_path):
    conn = _conn(tmp_path)
    captured = {}

    def chat(msgs):
        captured["user"] = msgs[1]["content"]
        return "今日简报：1 条待办"

    state = generate_daily_brief(conn, chat)

    assert state["brief"] == "今日简报：1 条待办"
    assert "验证支付回调" in captured["user"]
    assert store.latest_brief(conn, "daily")["content"] == "今日简报：1 条待办"
```

- [ ] **步骤 5：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_agent_librarian.py tests/test_agent_composer_proactive.py -v
```
预期：5 个测试 PASS（3 + 2）。

---

## 任务 6：人工守门与 API 接入

**文件：**
- 创建：`backend/app/agents/approvals.py`
- 创建：`backend/app/api_agents.py`
- 修改：`backend/app/main.py`
- 测试：`backend/tests/test_agent_approvals.py`
- 测试：`backend/tests/test_api_agents.py`

- [ ] **步骤 1：创建 `backend/app/agents/approvals.py`**

```python
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable

KNOWN_ACTIONS = {"merge_notes", "rewrite_note", "create_topic"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def propose(conn: sqlite3.Connection, action: str, payload: dict) -> int:
    if action not in KNOWN_ACTIONS:
        raise ValueError(f"unknown action: {action}")
    cur = conn.execute(
        "INSERT INTO approvals (action, payload_json, status, created_at) "
        "VALUES (?, ?, 'pending', ?)",
        (action, json.dumps(payload, ensure_ascii=False), _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_approvals(conn: sqlite3.Connection, status: str | None = None) -> list[dict]:
    sql = (
        "SELECT id, action, payload_json, status, created_at, decided_at FROM approvals"
    )
    params: tuple = ()
    if status:
        sql += " WHERE status = ?"
        params = (status,)
    sql += " ORDER BY id DESC"
    rows = conn.execute(sql, params).fetchall()
    return [
        {
            "id": r["id"],
            "action": r["action"],
            "payload": json.loads(r["payload_json"] or "{}"),
            "status": r["status"],
            "created_at": r["created_at"],
            "decided_at": r["decided_at"],
        }
        for r in rows
    ]


def decide(
    conn: sqlite3.Connection,
    approval_id: int,
    approve: bool,
    executor: Callable[[sqlite3.Connection, str, dict], Any] | None = None,
) -> dict:
    row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if row is None:
        raise ValueError("approval not found")
    if row["status"] != "pending":
        raise ValueError(f"approval already {row['status']}")
    payload = json.loads(row["payload_json"] or "{}")
    if approve and executor is not None:
        executor(conn, row["action"], payload)
    conn.execute(
        "UPDATE approvals SET status = ?, decided_at = ? WHERE id = ?",
        ("approved" if approve else "rejected", _now(), approval_id),
    )
    conn.commit()
    return {
        "id": approval_id,
        "status": "approved" if approve else "rejected",
        "action": row["action"],
    }


def default_executor(conn: sqlite3.Connection, action: str, payload: dict) -> None:
    """默认执行器：只记录执行结果，不做破坏性写回（原 Markdown 文件始终只读）。"""
    if action == "create_topic":
        from . import store

        store.save_topic(
            conn,
            str(payload.get("name") or "未命名主题"),
            str(payload.get("summary") or ""),
            [int(i) for i in payload.get("note_ids") or []],
        )
```

- [ ] **步骤 2：创建 `backend/app/api_agents.py`**

```python
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import db
from .agents import store as agent_store
from .agents.approvals import decide, default_executor, list_approvals, propose
from .agents.capture import run_capture
from .agents.composer import compose_weekly
from .agents.librarian import rebuild_topics
from .agents.proactive import generate_daily_brief
from .agents.query import answer_question

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


def _chat_fn(request: Request):
    fn = getattr(request.app.state, "chat_fn", None)
    if fn is None:
        raise HTTPException(status_code=503, detail="chat model not configured")
    return fn


class AskRequest(BaseModel):
    question: str
    limit: int = 10


class CaptureRequest(BaseModel):
    text: str


class ApprovalDecision(BaseModel):
    approve: bool


@router.post("/ask")
def ask(request: Request, body: AskRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = answer_question(conn, body.question, chat_fn)
        if state.get("error"):
            raise HTTPException(status_code=502, detail=state["error"])
        return {
            "answer": state.get("answer", ""),
            "citations": state.get("citations", []),
            "tool_trace": state.get("tool_trace", []),
        }
    finally:
        conn.close()


@router.post("/capture")
def capture(request: Request, body: CaptureRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = run_capture(conn, body.text, chat_fn)
        if state.get("error"):
            raise HTTPException(status_code=502, detail=state["error"])
        return {
            "note_id": state.get("saved_note_id"),
            "structured": state.get("structured", {}),
            "related": state.get("related", []),
        }
    finally:
        conn.close()


@router.post("/topics/rebuild")
def topics_rebuild(request: Request):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = rebuild_topics(conn, chat_fn)
        if state.get("error"):
            raise HTTPException(status_code=502, detail=state["error"])
        return {"topics": state.get("topics", [])}
    finally:
        conn.close()


@router.get("/topics")
def list_topics(request: Request):
    conn = _conn(request)
    try:
        return agent_store.list_topics(conn)
    finally:
        conn.close()


@router.post("/briefs/daily")
def daily_brief(request: Request):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = generate_daily_brief(conn, chat_fn)
        return {"brief": state.get("brief", "")}
    finally:
        conn.close()


@router.post("/briefs/weekly")
def weekly_brief(request: Request):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = compose_weekly(conn, chat_fn)
        return {"draft": state.get("draft", "")}
    finally:
        conn.close()


@router.get("/briefs/{kind}")
def get_brief(request: Request, kind: str):
    conn = _conn(request)
    try:
        brief = agent_store.latest_brief(conn, kind)
        if brief is None:
            raise HTTPException(status_code=404, detail="not found")
        return brief
    finally:
        conn.close()


@router.get("/approvals")
def get_approvals(request: Request, status: str | None = None):
    conn = _conn(request)
    try:
        return list_approvals(conn, status=status)
    finally:
        conn.close()


@router.post("/approvals/{approval_id}/decide")
def decide_approval(request: Request, approval_id: int, body: ApprovalDecision):
    conn = _conn(request)
    try:
        try:
            return decide(conn, approval_id, body.approve, default_executor)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        conn.close()
```

- [ ] **步骤 3：修改 `backend/app/main.py`**

在 import 区增加：
```python
from .api_agents import router as agents_router
```

在 `create_app` 内、`app.include_router(voice_router)` 之后增加：
```python
    app.include_router(agents_router)
```

- [ ] **步骤 4：编写 `backend/tests/test_agent_approvals.py` 与 `backend/tests/test_api_agents.py`**

```python
# backend/tests/test_agent_approvals.py
import pytest

from app import db
from app.agents import approvals


def _conn(tmp_path):
    conn = db.connect(tmp_path / "a.db")
    db.run_migrations(conn)
    return conn


def test_propose_and_list_pending(tmp_path):
    conn = _conn(tmp_path)
    approval_id = approvals.propose(conn, "merge_notes", {"note_ids": [1, 2]})
    rows = approvals.list_approvals(conn, status="pending")
    assert rows[0]["id"] == approval_id
    assert rows[0]["payload"] == {"note_ids": [1, 2]}
    with pytest.raises(ValueError):
        approvals.propose(conn, "delete_everything", {})


def test_decide_runs_executor_only_when_approved(tmp_path):
    conn = _conn(tmp_path)
    calls = []

    def executor(conn, action, payload):
        calls.append((action, payload))

    a1 = approvals.propose(conn, "create_topic", {"name": "上线", "note_ids": [1]})
    a2 = approvals.propose(conn, "rewrite_note", {"note_id": 1})

    result = approvals.decide(conn, a1, True, executor)
    assert result["status"] == "approved"
    assert calls == [("create_topic", {"name": "上线", "note_ids": [1]})]

    result = approvals.decide(conn, a2, False, executor)
    assert result["status"] == "rejected"
    assert len(calls) == 1

    with pytest.raises(ValueError):
        approvals.decide(conn, a1, True, executor)   # 已决策，不能重复
```

```python
# backend/tests/test_api_agents.py
import json

import pytest

from app import repo
from app.markdown.sync import sync_source
from app import db
from app.agents import store as agent_store
from app.agents.approvals import propose


@pytest.fixture
def agent_client(client):
    client.app.state.chat_fn = lambda msgs: json.dumps(
        {"action": "answer", "answer": "示例回答", "citations": []}
    )
    return client


def test_ask_requires_chat_fn(client):
    assert client.post("/api/ask", json={"question": "q"}).status_code == 503


def test_ask_returns_answer(agent_client):
    r = agent_client.post("/api/ask", json={"question": "我上周说了什么？"})
    assert r.status_code == 200
    assert r.json()["answer"] == "示例回答"


def test_capture_endpoint_creates_note(agent_client):
    agent_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"title": "临时笔记", "summary": "一句话", "bullets": [], "tags": [], "todos": []},
        ensure_ascii=False,
    )
    r = agent_client.post("/api/capture", json={"text": "随手记一句"})
    assert r.status_code == 200
    assert r.json()["note_id"] > 0


def test_topics_rebuild_and_list(agent_client):
    agent_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"topics": [{"name": "上线", "summary": "上线准备", "note_ids": [1]}]},
        ensure_ascii=False,
    )
    assert agent_client.post("/api/topics/rebuild").status_code == 200
    topics = agent_client.get("/api/topics").json()
    assert topics[0]["name"] == "上线"


def test_briefs_endpoints(agent_client):
    agent_client.app.state.chat_fn = lambda msgs: "今日简报内容"
    assert agent_client.post("/api/briefs/daily").json()["brief"] == "今日简报内容"
    assert agent_client.get("/api/briefs/daily").json()["content"] == "今日简报内容"
    assert agent_client.get("/api/briefs/weekly").status_code == 404


def test_approvals_endpoints(client):
    conn = db.connect(client.app.state.settings.db_path)
    approval_id = propose(conn, "create_topic", {"name": "主题A", "note_ids": [1]})
    conn.close()

    pending = client.get("/api/approvals?status=pending").json()
    assert pending[0]["id"] == approval_id

    r = client.post(f"/api/approvals/{approval_id}/decide", json={"approve": True})
    assert r.status_code == 200
    assert r.json()["status"] == "approved"

    conn = db.connect(client.app.state.settings.db_path)
    assert agent_store.list_topics(conn)[0]["name"] == "主题A"
    conn.close()

    assert client.post(f"/api/approvals/{approval_id}/decide", json={"approve": True}).status_code == 400
```

- [ ] **步骤 5：运行全部测试**

运行：
```bash
cd backend && uv run pytest -v
```
预期：计划 01~06 全部测试 PASS（9 + 18 + 36 + 27 + 25 + 本计划 30）。

---

## 完成标准

- `cd backend && uv run pytest -v` 全部 PASS；
- 迁移 `006_agents.sql` 建好 `agent_runs / approvals / topics / note_topics / briefs`；
- 五张 LangGraph 图可编译并离线（注入假 chat_fn）跑通：Capture（抽取→关联→落库）、Query（工具循环 + 引用 + 上限保护）、Librarian（主题归类）、Composer（周报草稿）、Proactive（每日简报）；
- 工具：`search_notes / read_note / get_transcript / list_todos`，支持 JSON 调度与错误处理；
- 人工守门：`proposals` 待审 → 批准/拒绝 → 执行器只在批准时执行，不可重复决策；
- API：`POST /api/ask`、`POST /api/capture`、`POST /api/topics/rebuild`、`GET /api/topics`、`POST /api/briefs/daily`、`POST /api/briefs/weekly`、`GET /api/briefs/{kind}`、`GET /api/approvals`、`POST /api/approvals/{id}/decide`；
- 没有执行 `git init`，没有产生任何 commit。
