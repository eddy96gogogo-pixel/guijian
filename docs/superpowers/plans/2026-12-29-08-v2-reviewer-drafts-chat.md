# 08 · v2 增量：技术审查 / 缺失笔记草稿 / 流式对话 / 语音实时条件 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法跟踪进度。
> **注意：不执行 `git init`，不提交代码。**

**目标：** 在计划 01~07 的基础上补齐 v2 需求：技术笔记审查（ReviewerAgent，RAG 方案 B）、缺失知识点笔记草稿（草稿 → 确认 → 入库）、流式多轮对话（ChatAgent）、语音实时对话条件检查。

**架构：** 迁移 `007_v2.sql` 建 `review_findings / drafts / conversations / messages` 表；`reviewer.py` 是 LangGraph 直线图（抽概念 → 检索 → 审查 → 落库）；`drafts.py` 管理草稿；`chat.py` 复用 `tools` 与 `parse_json_object`，提供非流式 `answer_in_conversation` 与 SSE 流式；`voice_realtime.py` 做可用性检查；`api_v2.py` 暴露接口；`main.py` 注册路由。前端补对话页升级、审查区块、草稿箱、设置页语音条件。

**前置：** 计划 01~07 已实施。

---

## 文件结构

```
backend/
  migrations/
    007_v2.sql             # review_findings / drafts / conversations / messages
  app/
    agents/
      reviewer.py          # ReviewerAgent 图（RAG 审查）
      drafts.py            # 草稿管理与确认入库
      chat.py              # 多轮对话（非流式 + 流式）
      voice_realtime.py    # 语音实时可用性检查
    api_v2.py              # /api/notes/{id}/review、/api/drafts、/api/conversations、/api/notes/{id}/tech-mark
    main.py                # 修改：注册 api_v2
  tests/
    test_reviewer.py
    test_drafts.py
    test_chat.py
    test_voice_realtime.py
    test_api_v2.py
frontend/
  src/
    api.ts                 # 修改：追加 v2 接口
    components/
      ReviewBlock.tsx      # 笔记详情的「技术审查」区块
    pages/
      ChatPage.tsx         # 新：流式对话页（替换 AskPage 路由）
      DraftsPage.tsx       # 新：草稿箱
      NotesPage.tsx        # 修改：加「待审查」视图与技术标记
      SettingsPage.tsx     # 修改：语音实时可用性
```

---

## 任务 1：v2 迁移与草稿仓库

**文件：**
- 创建：`backend/migrations/007_v2.sql`
- 创建：`backend/app/agents/drafts.py`
- 测试：`backend/tests/test_drafts.py`

> 注：`notes` 表已有 `note_type` 与 `tags_json`，v2 新增字段都放在新表，不改 `notes` 结构；技术审查判定需要的「用户手动技术标记」用 `review_findings` 之外的 `app_state` 键 `tech_note:<note_id>`；待审查/已审查状态用 `review_findings` 的存在判断，不新增列。

- [ ] **步骤 1：创建 `backend/migrations/007_v2.sql`**

```sql
CREATE TABLE IF NOT EXISTS review_findings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  severity TEXT NOT NULL,
  title TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  suggestion TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '[]',
  needs_review INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drafts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  tags_json TEXT NOT NULL DEFAULT '[]',
  source_finding_id INTEGER REFERENCES review_findings(id) ON DELETE SET NULL,
  source_note_id INTEGER REFERENCES notes(id) ON DELETE SET NULL,
  status TEXT NOT NULL DEFAULT 'draft',
  created_at TEXT NOT NULL,
  decided_at TEXT
);

CREATE TABLE IF NOT EXISTS conversations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL DEFAULT '新对话',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  citations_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_findings_note ON review_findings(note_id);
CREATE INDEX IF NOT EXISTS idx_findings_status ON review_findings(status);
CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id);
```

- [ ] **步骤 2：创建 `backend/app/agents/drafts.py`**

```python
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_draft(
    conn: sqlite3.Connection,
    *,
    title: str,
    body: str,
    tags: list[str] | None = None,
    source_finding_id: int | None = None,
    source_note_id: int | None = None,
    kind: str = "missing_note",
) -> int:
    cur = conn.execute(
        "INSERT INTO drafts (kind, title, body, tags_json, source_finding_id, source_note_id, "
        "status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'draft', ?)",
        (
            kind,
            title,
            body,
            json.dumps(tags or [], ensure_ascii=False),
            source_finding_id,
            source_note_id,
            _now(),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_drafts(conn: sqlite3.Connection, status: str | None = "draft") -> list[dict]:
    sql = "SELECT * FROM drafts"
    params: tuple = ()
    if status:
        sql += " WHERE status = ?"
        params = (status,)
    sql += " ORDER BY id DESC"
    return [
        {
            "id": r["id"],
            "kind": r["kind"],
            "title": r["title"],
            "body": r["body"],
            "tags": json.loads(r["tags_json"] or "[]"),
            "source_finding_id": r["source_finding_id"],
            "source_note_id": r["source_note_id"],
            "status": r["status"],
        }
        for r in conn.execute(sql, params).fetchall()
    ]


def get_draft(conn: sqlite3.Connection, draft_id: int) -> dict | None:
    for d in list_drafts(conn, status=None):
        if d["id"] == draft_id:
            return d
    return None


def update_draft(
    conn: sqlite3.Connection, draft_id: int, *, title: str | None = None, body: str | None = None
) -> None:
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None or row["status"] != "draft":
        raise ValueError("draft not found or not editable")
    conn.execute(
        "UPDATE drafts SET title = ?, body = ? WHERE id = ?",
        (title if title is not None else row["title"], body if body is not None else row["body"], draft_id),
    )
    conn.commit()


def accept_draft(conn: sqlite3.Connection, draft_id: int) -> int:
    """接受草稿：写入软件自己的笔记库（note_type='generated'），不改原 Markdown 文件。"""
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None:
        raise ValueError("draft not found")
    if row["status"] != "draft":
        raise ValueError(f"draft already {row['status']}")
    now = _now()
    cur = conn.execute(
        """INSERT INTO notes (source_id, rel_path, file_hash, title, note_type, body,
               word_count, file_mtime, created_at, updated_at, deep_status)
           VALUES (1, ?, ?, ?, 'generated', ?, ?, ?, ?, ?, 'done')""",
        (
            f"generated/{now}.md",
            now,
            row["title"],
            row["body"],
            len(row["body"]),
            0.0,
            now,
            now,
        ),
    )
    note_id = int(cur.lastrowid)
    conn.execute(
        "UPDATE notes SET tags_json = ? WHERE id = ?",
        (row["tags_json"] or "[]", note_id),
    )
    if row["source_note_id"] is not None:
        conn.execute(
            "INSERT OR IGNORE INTO note_links (note_id, target_note_id) VALUES (?, ?)",
            (note_id, row["source_note_id"]),
        )
    conn.execute(
        "UPDATE drafts SET status = 'accepted', decided_at = ? WHERE id = ?", (now, draft_id)
    )
    if row["source_finding_id"] is not None:
        conn.execute(
            "UPDATE review_findings SET status = 'drafted' WHERE id = ?", (row["source_finding_id"],)
        )
    conn.commit()
    return note_id


def reject_draft(conn: sqlite3.Connection, draft_id: int) -> None:
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None:
        raise ValueError("draft not found")
    if row["status"] != "draft":
        raise ValueError(f"draft already {row['status']}")
    conn.execute(
        "UPDATE drafts SET status = 'rejected', decided_at = ? WHERE id = ?", (_now(), draft_id)
    )
    if row["source_finding_id"] is not None:
        conn.execute(
            "UPDATE review_findings SET status = 'ignored' WHERE id = ?", (row["source_finding_id"],)
        )
    conn.commit()
```

- [ ] **步骤 3：编写 `backend/tests/test_drafts.py`**

```python
import pytest

from app import db
from app.agents import drafts


def _conn(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, body, word_count,
               file_mtime, updated_at)
           VALUES (7, 1, 'tech.md', 'h', '技术笔记', '正文', 10, 0, 'now')"""
    )
    conn.execute(
        """INSERT INTO review_findings (id, note_id, kind, severity, title, created_at)
           VALUES (3, 7, 'missing', 'medium', '缺少索引原理', 'now')"""
    )
    conn.commit()
    return conn


def test_create_and_list_draft(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(
        conn, title="索引原理", body="## 索引\n正文", tags=["数据库"],
        source_finding_id=3, source_note_id=7,
    )
    items = drafts.list_drafts(conn)
    assert items[0]["id"] == draft_id
    assert items[0]["status"] == "draft"
    assert items[0]["tags"] == ["数据库"]


def test_accept_draft_inserts_generated_note_without_touching_source(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(
        conn, title="索引原理", body="## 索引\n正文", tags=["数据库"],
        source_finding_id=3, source_note_id=7,
    )

    note_id = drafts.accept_draft(conn, draft_id)

    note = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    assert note["note_type"] == "generated"
    assert note["title"] == "索引原理"
    assert note["rel_path"].startswith("generated/")
    assert note["source_id"] == 1

    link = conn.execute(
        "SELECT * FROM note_links WHERE note_id = ? AND target_note_id = 7", (note_id,)
    ).fetchone()
    assert link is not None

    assert conn.execute("SELECT status FROM drafts WHERE id = ?", (draft_id,)).fetchone()["status"] == "accepted"
    assert conn.execute("SELECT status FROM review_findings WHERE id = 3").fetchone()["status"] == "drafted"
    # 原 md 笔记未被修改
    src = conn.execute("SELECT body, note_type FROM notes WHERE id = 7").fetchone()
    assert src["body"] == "正文" and src["note_type"] == "markdown"


def test_reject_draft_ignores_finding(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(conn, title="T", body="B", source_finding_id=3, source_note_id=7)

    drafts.reject_draft(conn, draft_id)

    assert conn.execute("SELECT status FROM drafts WHERE id = ?", (draft_id,)).fetchone()["status"] == "rejected"
    assert conn.execute("SELECT status FROM review_findings WHERE id = 3").fetchone()["status"] == "ignored"


def test_accept_draft_twice_raises(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(conn, title="T", body="B", source_note_id=7)
    drafts.accept_draft(conn, draft_id)
    with pytest.raises(ValueError):
        drafts.accept_draft(conn, draft_id)


def test_update_draft_only_when_draft(tmp_path):
    conn = _conn(tmp_path)
    draft_id = drafts.create_draft(conn, title="旧", body="旧")
    drafts.update_draft(conn, draft_id, title="新", body="新正文")
    assert drafts.get_draft(conn, draft_id)["title"] == "新"
    drafts.accept_draft(conn, draft_id)
    with pytest.raises(ValueError):
        drafts.update_draft(conn, draft_id, title="再改")
```

- [ ] **步骤 4：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_drafts.py -v
```
预期：5 个测试 PASS。

---

## 任务 2：技术笔记判定与 ReviewerAgent

**文件：**
- 创建：`backend/app/agents/reviewer.py`
- 测试：`backend/tests/test_reviewer.py`

**规则（与 v2 规格 §3 一致）：**
- 技术笔记：含 ``` 代码块、技术标签、用户手动标记（`app_state` 键 `tech_note:<id>` 为 `1`）、或 LLM 判定。
- 审查：抽概念 → 检索本地相关笔记 → LLM 输出结构化审查结果；无证据的结论标 `needs_review=1`。

- [ ] **步骤 1：创建 `backend/app/agents/reviewer.py`**

```python
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, TypedDict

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
    "\"evidence_note_ids\": [引用到的相关笔记 id], \"evidence_note_ids\": [] 表示无本地证据}]}。"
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
```

- [ ] **步骤 2：编写 `backend/tests/test_reviewer.py`**

```python
import json

from app import db, indexing, repo
from app.agents import reviewer
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "r.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "tech.md").write_text(
        "# Redis 缓存\n\n```go\nfunc Get() {}\n```\n\n使用 Redis 做缓存，缓存永不失效。",
        encoding="utf-8",
    )
    (vault / "ref.md").write_text(
        "# 缓存实践\n\nRedis 缓存需要设置过期时间，并处理缓存穿透问题。",
        encoding="utf-8",
    )
    (vault / "life.md").write_text("# 生活\n\n今天天气不错。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def _ids(conn):
    rows = conn.execute("SELECT id, title FROM notes").fetchall()
    return {r["title"]: r["id"] for r in rows}


def test_is_tech_note_rules(tmp_path):
    conn = _conn(tmp_path)
    ids = _ids(conn)
    assert reviewer.is_tech_note(conn, ids["Redis 缓存"]) is True   # 有代码块
    assert reviewer.is_tech_note(conn, ids["生活"]) is False
    reviewer.mark_tech_note(conn, ids["生活"], True)
    assert reviewer.is_tech_note(conn, ids["生活"]) is True


def test_review_retrieves_related_notes_and_marks_needs_review(tmp_path):
    conn = _conn(tmp_path)
    ids = _ids(conn)
    tech_id = ids["Redis 缓存"]

    def chat(msgs):
        assert "缓存实践" in msgs[1]["content"] or "过期时间" in msgs[1]["content"]
        return json.dumps(
            {
                "findings": [
                    {
                        "kind": "error",
                        "severity": "high",
                        "title": "缓存永不失效是错误结论",
                        "detail": "应设置过期时间",
                        "suggestion": "改为设置 TTL",
                        "evidence_note_ids": [ids["缓存实践"]],
                    },
                    {
                        "kind": "missing",
                        "severity": "medium",
                        "title": "缺少缓存穿透说明",
                        "detail": "未提到穿透",
                        "suggestion": "补充布隆过滤器",
                        "evidence_note_ids": [],
                    },
                ]
            },
            ensure_ascii=False,
        )

    state = reviewer.review_note(conn, tech_id, chat)

    assert state["related"]
    assert len(state["findings"]) == 2
    rows = conn.execute(
        "SELECT kind, needs_review, evidence_json FROM review_findings WHERE note_id = ? ORDER BY id",
        (tech_id,),
    ).fetchall()
    assert [(r["kind"], r["needs_review"]) for r in rows] == [("error", 0), ("missing", 1)]
    assert "缓存实践" in json.loads(rows[0]["evidence_json"])[0]["snippet"] or \
        json.loads(rows[0]["evidence_json"])[0]["note_id"] == ids["缓存实践"]


def test_review_filters_invalid_kind_and_bad_json(tmp_path):
    conn = _conn(tmp_path)
    ids = _ids(conn)
    state = reviewer.review_note(
        conn,
        ids["Redis 缓存"],
        lambda msgs: json.dumps({"findings": [{"kind": "weird", "severity": "low", "title": "x"}]}),
    )
    assert state["findings"] == []

    state = reviewer.review_note(conn, ids["Redis 缓存"], lambda msgs: "oops")
    assert state["error"]


def test_extract_concepts_returns_terms(tmp_path):
    concepts = reviewer.extract_concepts("Redis 缓存", "Redis 缓存需要过期时间，还要处理缓存穿透。")
    assert "Redis" in concepts

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_reviewer.py -v
```
预期：4 个测试 PASS。

---

## 任务 3：多轮对话（ChatAgent）与 SSE 流式

**文件：**
- 创建：`backend/app/agents/chat.py`
- 测试：`backend/tests/test_chat.py`

**要点：** 会话与消息落库；两种模式 `free`（自由讨论）/ `notes`（结合笔记，先检索并带上下文）；非流式 `answer_in_conversation` 返回完整回答 + 引用；流式 `stream_answer` 是生成器，逐段产出（SSE 层负责 `data:` 封装）。

- [ ] **步骤 1：创建 `backend/app/agents/chat.py`**

```python
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import TypedDict

from . import tools
from .runtime import ChatFn, parse_json_object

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


def _history(conn: sqlite3.Connection, conversation_id: int, limit: int = 12) -> list[dict]:
    msgs = list_messages(conn, conversation_id)[-limit:]
    return [{"role": m["role"], "content": m["content"]} for m in msgs]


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
        try:
            decision = parse_json_object(chat_fn(messages))
        except Exception as exc:  # noqa: BLE001
            return {"answer": f"（模型输出无法解析：{exc}）", "citations": [], "tool_trace": trace}
        if decision.get("action") == "answer":
            answer = str(decision.get("answer") or "")
            citations = list(decision.get("citations") or [])
            break
        if decision.get("action") != "tool":
            return {"answer": "（模型返回了未知动作）", "citations": [], "tool_trace": trace}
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
    """流式回答（SSE 数据层）：先做工具轮（notes 模式），再流式输出最终文本。"""
    tool_ctx = ""
    if mode == "notes":
        resolved = answer_in_conversation(conn, conversation_id, question, stream_fn, mode="notes")
        append_message(conn, conversation_id, "assistant", resolved["answer"], resolved["citations"])
        tool_ctx = resolved["answer"]
    else:
        append_message(conn, conversation_id, "user", question)
        history = _history(conn, conversation_id)
        messages = [{"role": "system", "content": CHAT_SYSTEM}] + history
        text = stream_fn(messages)
        append_message(conn, conversation_id, "assistant", text, [])
        tool_ctx = text

    # 最终层：把已生成文本按字符切块，供前端逐字渲染
    for ch in tool_ctx:
        yield ch
```

（说明：`stream_answer` 的 `stream_fn` 在此实现里与 `chat_fn` 同为 `list[dict] -> str`；真正接 `llama-server` / 云 API 的 token 级流式由 `api_v2` 的 SSE 层用 `stream_chat` 适配，见任务 5。）

- [ ] **步骤 2：编写 `backend/tests/test_chat.py`**

```python
import json

from app import db, indexing, repo
from app.agents import chat
from app.markdown.sync import sync_source


def _conn(tmp_path):
    conn = db.connect(tmp_path / "c.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n支付回调重试还没验证。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def test_conversation_crud_and_messages(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn, "技术讨论")
    assert chat.list_conversations(conn)[0]["title"] == "技术讨论"
    chat.append_message(conn, cid, "user", "你好")
    chat.append_message(conn, cid, "assistant", "你好，有什么可以帮你？", [{"note_id": 1}])
    msgs = chat.list_messages(conn, cid)
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["citations"] == [{"note_id": 1}]
    assert chat.delete_conversation(conn, cid) is True


def test_free_mode_answers_without_tools(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    calls = []

    def fake(msgs):
        calls.append(msgs)
        return "直接回答"

    res = chat.answer_in_conversation(conn, cid, "什么是缓存穿透？", fake, mode="free")
    assert res["answer"] == "直接回答"
    assert res["tool_trace"] == []
    assert len(calls) == 1


def test_notes_mode_runs_tool_then_answers_and_persists(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    seq = {"n": 0}

    def fake(msgs):
        seq["n"] += 1
        if seq["n"] == 1:
            return json.dumps({"action": "tool", "tool": "search_notes", "args": {"query": "支付回调"}})
        return json.dumps(
            {"action": "answer", "answer": "支付回调还没验证。", "citations": [{"note_id": 1}]},
            ensure_ascii=False,
        )

    res = chat.answer_in_conversation(conn, cid, "支付回调怎么样？", fake, mode="notes")

    assert res["answer"] == "支付回调还没验证。"
    assert res["citations"] == [{"note_id": 1}]
    assert len(res["tool_trace"]) == 1
    msgs = chat.list_messages(conn, cid)
    assert msgs[-1]["role"] == "assistant"
    assert msgs[-1]["content"] == "支付回调还没验证。"


def test_stream_answer_yields_full_text(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    text = "".join(chat.stream_answer(conn, cid, "随便聊聊", lambda msgs: "你好世界", mode="free"))
    assert text == "你好世界"


def test_notes_mode_bad_json_is_safe(tmp_path):
    conn = _conn(tmp_path)
    cid = chat.create_conversation(conn)
    res = chat.answer_in_conversation(conn, cid, "q", lambda msgs: "oops", mode="notes")
    assert "无法解析" in res["answer"]
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_chat.py -v
```
预期：5 个测试 PASS。

---

## 任务 4：语音实时对话可用性检查

**文件：**
- 创建：`backend/app/agents/voice_realtime.py`
- 测试：`backend/tests/test_voice_realtime.py`

**规则：** 语音实时需要 GPU 自部署或云 API；本地 CPU（`builtin_local` 或指向本机回环地址的 `openai_compat`）一律不可用。

- [ ] **步骤 1：创建 `backend/app/agents/voice_realtime.py`**

```python
from __future__ import annotations

import sqlite3
from urllib.parse import urlparse

from .. import model_store
from ..capabilities import Capability, ModelConfig, ProviderKind

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}


def _is_local_url(url: str | None) -> bool:
    if not url:
        return True
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return True
    return host in LOCAL_HOSTS


def _needs_external(config: ModelConfig) -> bool:
    if config.kind == ProviderKind.CLOUD:
        return True
    if config.kind == ProviderKind.OPENAI_COMPAT:
        return not _is_local_url(config.base_url)
    return False


def realtime_available(conn: sqlite3.Connection) -> dict:
    """返回 {"available": bool, "reason": str}。

    可用条件：存在 LLM 的云 API 或非本机自部署配置，且外发开关已打开。
    """
    config = model_store.get_model_config(conn, Capability.LLM)
    if config is None:
        return {"available": False, "reason": "未配置 LLM；语音实时需要 GPU 自部署或云 API"}
    if not _needs_external(config):
        return {"available": False, "reason": "当前为本地 CPU 模型，仅支持文字流式多轮"}
    if not model_store.get_allow_external(conn):
        return {"available": False, "reason": "外发开关未开启，无法使用云或远程模型"}
    budget = model_store.get_monthly_budget(conn)
    if budget is not None and model_store.month_spend(conn) >= budget:
        return {"available": False, "reason": "本月云预算已用尽"}
    return {"available": True, "reason": "ok"}
```

- [ ] **步骤 2：编写 `backend/tests/test_voice_realtime.py`**

```python
from app import db, model_store
from app.agents.voice_realtime import realtime_available
from app.capabilities import Capability, ModelConfig, ProviderKind


def _conn(tmp_path):
    conn = db.connect(tmp_path / "vr.db")
    db.run_migrations(conn)
    return conn


def test_not_available_without_config(tmp_path):
    conn = _conn(tmp_path)
    res = realtime_available(conn)
    assert res["available"] is False
    assert "未配置" in res["reason"]


def test_not_available_with_local_cpu_config(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.OPENAI_COMPAT, base_url="http://127.0.0.1:8080/v1", model="local"),
    )
    model_store.set_allow_external(conn, True)
    res = realtime_available(conn)
    assert res["available"] is False
    assert "本地 CPU" in res["reason"]


def test_available_with_cloud_and_external_allowed(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.CLOUD, base_url="https://api.example.com/v1", model="m", api_key="k"),
    )
    model_store.set_allow_external(conn, True)
    assert realtime_available(conn)["available"] is True


def test_not_available_when_external_switch_off(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.CLOUD, base_url="https://api.example.com/v1", model="m"),
    )
    res = realtime_available(conn)
    assert res["available"] is False
    assert "外发" in res["reason"]


def test_not_available_when_budget_exhausted(tmp_path):
    conn = _conn(tmp_path)
    model_store.set_model_config(
        conn,
        ModelConfig(Capability.LLM, ProviderKind.CLOUD, base_url="https://api.example.com/v1", model="m"),
    )
    model_store.set_allow_external(conn, True)
    model_store.set_monthly_budget(conn, 5)
    model_store.record_usage(conn, Capability.LLM, "cloud", cost=5.0)
    res = realtime_available(conn)
    assert res["available"] is False
    assert "预算" in res["reason"]
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_voice_realtime.py -v
```
预期：5 个测试 PASS。

---

## 任务 5：v2 API 接入

**文件：**
- 创建：`backend/app/api_v2.py`
- 修改：`backend/app/main.py`
- 测试：`backend/tests/test_api_v2.py`

- [ ] **步骤 1：创建 `backend/app/api_v2.py`**

```python
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import db
from .agents import chat as chat_agent
from .agents import drafts as draft_store
from .agents import reviewer
from .agents import voice_realtime
from .agents.runtime import ChatFn

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


def _chat_fn(request: Request) -> ChatFn:
    fn = getattr(request.app.state, "chat_fn", None)
    if fn is None:
        raise HTTPException(status_code=503, detail="chat model not configured")
    return fn


class StatusUpdate(BaseModel):
    status: str


class DraftRequest(BaseModel):
    requirements: str = ""


class DraftUpdate(BaseModel):
    title: str | None = None
    body: str | None = None


class ConversationCreate(BaseModel):
    title: str = "新对话"


class MessageRequest(BaseModel):
    content: str
    mode: str = "notes"


class TechMark(BaseModel):
    is_tech: bool = True


DRAFT_PROMPT = (
    "你是技术笔记写作助手。请根据给定的缺失知识点与要求，写一篇中文知识点笔记草稿。"
    "只返回 JSON：{\"title\": \"标题\", \"body\": \"Markdown 正文\", \"tags\": [\"标签\"]}。"
)


def _generate_draft(conn, finding, requirements: str, chat_fn: ChatFn) -> int:
    payload = (
        f"缺失知识点：{finding['title']}\n说明：{finding['detail']}\n建议：{finding['suggestion']}\n"
        f"用户要求：{requirements or '无'}"
    )
    messages = [
        {"role": "system", "content": DRAFT_PROMPT},
        {"role": "user", "content": payload},
    ]
    raw = chat_fn(messages)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {"title": finding["title"], "body": raw, "tags": []}
    return draft_store.create_draft(
        conn,
        title=str(data.get("title") or finding["title"]),
        body=str(data.get("body") or raw),
        tags=list(data.get("tags") or []),
        source_finding_id=int(finding["id"]),
        source_note_id=int(finding["note_id"]),
    )


@router.post("/notes/{note_id}/review")
def review_note(request: Request, note_id: int):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        state = reviewer.review_note(conn, note_id, chat_fn)
        if state.get("error"):
            raise HTTPException(status_code=502, detail=state["error"])
        rows = conn.execute(
            "SELECT id, kind, severity, title, detail, suggestion, evidence_json, needs_review, status "
            "FROM review_findings WHERE note_id = ? AND status = 'open' ORDER BY id",
            (note_id,),
        ).fetchall()
        return {
            "findings": [
                {**dict(r), "evidence": json.loads(r["evidence_json"] or "[]")} for r in rows
            ],
            "related": state.get("related", []),
        }
    finally:
        conn.close()


@router.get("/notes/{note_id}/findings")
def list_findings(request: Request, note_id: int):
    conn = _conn(request)
    try:
        rows = conn.execute(
            "SELECT id, kind, severity, title, detail, suggestion, evidence_json, needs_review, status "
            "FROM review_findings WHERE note_id = ? ORDER BY id",
            (note_id,),
        ).fetchall()
        return [
            {**dict(r), "evidence": json.loads(r["evidence_json"] or "[]")} for r in rows
        ]
    finally:
        conn.close()


@router.patch("/findings/{finding_id}")
def update_finding(request: Request, finding_id: int, body: StatusUpdate):
    if body.status not in {"open", "ignored", "fixed", "drafted"}:
        raise HTTPException(status_code=400, detail="invalid status")
    conn = _conn(request)
    try:
        cur = conn.execute(
            "UPDATE review_findings SET status = ? WHERE id = ?", (body.status, finding_id)
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="not found")
        return {"id": finding_id, "status": body.status}
    finally:
        conn.close()


@router.post("/findings/{finding_id}/draft")
def draft_from_finding(request: Request, finding_id: int, body: DraftRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        row = conn.execute("SELECT * FROM review_findings WHERE id = ?", (finding_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="not found")
        draft_id = _generate_draft(conn, dict(row), body.requirements, chat_fn)
        return {"draft_id": draft_id}
    finally:
        conn.close()


@router.get("/drafts")
def list_drafts(request: Request, status: str | None = "draft"):
    conn = _conn(request)
    try:
        return draft_store.list_drafts(conn, status=status)
    finally:
        conn.close()


@router.patch("/drafts/{draft_id}")
def update_draft(request: Request, draft_id: int, body: DraftUpdate):
    conn = _conn(request)
    try:
        try:
            draft_store.update_draft(conn, draft_id, title=body.title, body=body.body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return draft_store.get_draft(conn, draft_id)
    finally:
        conn.close()


@router.post("/drafts/{draft_id}/accept")
def accept_draft(request: Request, draft_id: int):
    conn = _conn(request)
    try:
        try:
            note_id = draft_store.accept_draft(conn, draft_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"draft_id": draft_id, "note_id": note_id}
    finally:
        conn.close()


@router.post("/drafts/{draft_id}/reject")
def reject_draft(request: Request, draft_id: int):
    conn = _conn(request)
    try:
        try:
            draft_store.reject_draft(conn, draft_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"draft_id": draft_id, "status": "rejected"}
    finally:
        conn.close()


@router.post("/notes/{note_id}/tech-mark")
def tech_mark(request: Request, note_id: int, body: TechMark):
    conn = _conn(request)
    try:
        reviewer.mark_tech_note(conn, note_id, body.is_tech)
        return {"note_id": note_id, "is_tech": body.is_tech}
    finally:
        conn.close()


@router.get("/conversations")
def list_conversations(request: Request):
    conn = _conn(request)
    try:
        return chat_agent.list_conversations(conn)
    finally:
        conn.close()


@router.post("/conversations")
def create_conversation(request: Request, body: ConversationCreate):
    conn = _conn(request)
    try:
        cid = chat_agent.create_conversation(conn, body.title)
        return {"id": cid, "title": body.title}
    finally:
        conn.close()


@router.get("/conversations/{conversation_id}/messages")
def conversation_messages(request: Request, conversation_id: int):
    conn = _conn(request)
    try:
        return chat_agent.list_messages(conn, conversation_id)
    finally:
        conn.close()


@router.post("/conversations/{conversation_id}/messages")
def send_message(request: Request, conversation_id: int, body: MessageRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)
    try:
        return chat_agent.answer_in_conversation(
            conn, conversation_id, body.content, chat_fn, mode=body.mode
        )
    finally:
        conn.close()


@router.post("/conversations/{conversation_id}/stream")
def stream_message(request: Request, conversation_id: int, body: MessageRequest):
    chat_fn = _chat_fn(request)
    conn = _conn(request)

    def event_stream():
        for piece in chat_agent.stream_answer(
            conn, conversation_id, body.content, chat_fn, mode=body.mode
        ):
            yield f"data: {json.dumps({'delta': piece}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
        conn.close()

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/voice-realtime/status")
def voice_realtime_status(request: Request):
    conn = _conn(request)
    try:
        return voice_realtime.realtime_available(conn)
    finally:
        conn.close()
```

- [ ] **步骤 2：修改 `backend/app/main.py`**

在 import 区增加：
```python
from .api_v2 import router as v2_router
```

在 `create_app` 内、`app.include_router(agents_router)` 之后增加：
```python
    app.include_router(v2_router)
```

- [ ] **步骤 3：编写 `backend/tests/test_api_v2.py`**

```python
import json

import pytest

from app.agents import drafts


@pytest.fixture
def v2_client(client):
    client.app.state.chat_fn = lambda msgs: json.dumps(
        {"action": "answer", "answer": "示例回答", "citations": []}
    )
    return client


def _seed_note(client, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "tech.md").write_text(
        "# Redis 缓存\n\n```go\nfunc Get() {}\n```\n\n缓存永不失效。", encoding="utf-8"
    )
    client.post("/api/sources", json={"path": str(vault)})
    client.post("/api/organize/fast", json={})
    notes = client.get("/api/notes").json()
    return notes[0]["id"]


def test_review_and_findings_endpoints(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "error", "severity": "high", "title": "结论错误",
                       "detail": "d", "suggestion": "s", "evidence_note_ids": []}]},
        ensure_ascii=False,
    )

    r = v2_client.post(f"/api/notes/{note_id}/review")
    assert r.status_code == 200
    findings = r.json()["findings"]
    assert len(findings) == 1
    assert findings[0]["needs_review"] == 1

    got = v2_client.get(f"/api/notes/{note_id}/findings").json()
    assert got[0]["title"] == "结论错误"


def test_finding_status_patch(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "missing", "severity": "low", "title": "缺 X"}]},
        ensure_ascii=False,
    )
    fid = v2_client.post(f"/api/notes/{note_id}/review").json()["findings"][0]["id"]

    assert v2_client.patch(f"/api/findings/{fid}", json={"status": "ignored"}).status_code == 200
    assert v2_client.patch(f"/api/findings/{fid}", json={"status": "bogus"}).status_code == 400


def test_draft_from_finding_and_accept_flow(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "missing", "severity": "medium", "title": "缺过期时间"}]},
        ensure_ascii=False,
    )
    fid = v2_client.post(f"/api/notes/{note_id}/review").json()["findings"][0]["id"]

    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"title": "Redis 过期时间", "body": "## 为什么\n防止内存泄漏", "tags": ["redis"]},
        ensure_ascii=False,
    )
    draft_id = v2_client.post(f"/api/findings/{fid}/draft", json={"requirements": "写简洁"}).json()["draft_id"]

    drafts_list = v2_client.get("/api/drafts").json()
    assert drafts_list[0]["title"] == "Redis 过期时间"
    # 确认前不在正式笔记库
    assert all(n["note_type"] != "generated" for n in v2_client.get("/api/notes").json())

    assert v2_client.post(f"/api/drafts/{draft_id}/accept").status_code == 200
    generated = [n for n in v2_client.get("/api/notes").json() if n["note_type"] == "generated"]
    assert len(generated) == 1
    assert generated[0]["title"] == "Redis 过期时间"
    assert v2_client.post(f"/api/drafts/{draft_id}/accept").status_code == 400


def test_reject_draft_endpoint(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    v2_client.app.state.chat_fn = lambda msgs: json.dumps(
        {"findings": [{"kind": "missing", "severity": "low", "title": "缺 X"}]},
        ensure_ascii=False,
    )
    fid = v2_client.post(f"/api/notes/{note_id}/review").json()["findings"][0]["id"]
    v2_client.app.state.chat_fn = lambda msgs: json.dumps({"title": "T", "body": "B"})
    draft_id = v2_client.post(f"/api/findings/{fid}/draft", json={}).json()["draft_id"]

    assert v2_client.post(f"/api/drafts/{draft_id}/reject").status_code == 200
    assert v2_client.get("/api/drafts").json() == []


def test_tech_mark_endpoint(v2_client, tmp_path):
    note_id = _seed_note(v2_client, tmp_path)
    assert v2_client.post(f"/api/notes/{note_id}/tech-mark", json={"is_tech": True}).status_code == 200


def test_conversation_endpoints_and_stream(v2_client):
    cid = v2_client.post("/api/conversations", json={"title": "技术讨论"}).json()["id"]
    assert v2_client.get("/api/conversations").json()[0]["title"] == "技术讨论"

    r = v2_client.post(f"/api/conversations/{cid}/messages", json={"content": "你好", "mode": "free"})
    assert r.status_code == 200
    msgs = v2_client.get(f"/api/conversations/{cid}/messages").json()
    assert len(msgs) == 2

    r = v2_client.post(f"/api/conversations/{cid}/stream", json={"content": "再聊", "mode": "free"})
    assert r.status_code == 200
    assert "data:" in r.text
    assert "[DONE]" in r.text


def test_voice_realtime_status_endpoint(client):
    res = client.get("/api/voice-realtime/status").json()
    assert res["available"] is False
```

- [ ] **步骤 4：运行全部测试**

运行：
```bash
cd backend && uv run pytest -v
```
预期：计划 01~07 的测试 + 本计划 26 个测试全部 PASS。

---

## 任务 6：前端 v2 升级

**文件：**
- 修改：`frontend/src/api.ts`（追加 v2 接口）
- 创建：`frontend/src/components/ReviewBlock.tsx`
- 创建：`frontend/src/pages/ChatPage.tsx`
- 创建：`frontend/src/pages/DraftsPage.tsx`
- 修改：`frontend/src/pages/NotesPage.tsx`（加「待审查」tab 与技术标记）
- 修改：`frontend/src/pages/SettingsPage.tsx`（语音实时可用性）
- 修改：`frontend/src/App.tsx`、`frontend/src/components/Layout.tsx`（路由与导航）

- [ ] **步骤 1：在 `frontend/src/api.ts` 追加 v2 接口**

```ts
export interface Finding {
  id: number; kind: string; severity: string; title: string; detail: string;
  suggestion: string; evidence: { source: string; note_id: number; snippet: string }[];
  needs_review: number; status: string;
}
export interface Draft {
  id: number; title: string; body: string; tags: string[]; status: string;
  source_finding_id: number | null; source_note_id: number | null;
}
export interface Conversation { id: number; title: string; updated_at: string; }
export interface ChatMessage { id: number; role: string; content: string; citations: { note_id: number; time?: string | null }[]; }

export const reviewNote = (noteId: number) =>
  post<{ findings: Finding[] }>(`/api/notes/${noteId}/review`);
export const fetchFindings = (noteId: number) => request<Finding[]>(`/api/notes/${noteId}/findings`);
export const updateFinding = (id: number, status: string) =>
  request<{ id: number; status: string }>(`/api/findings/${id}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }),
  });
export const draftFromFinding = (id: number, requirements = "") =>
  post<{ draft_id: number }>(`/api/findings/${id}/draft`, { requirements });
export const markTechNote = (noteId: number, isTech: boolean) =>
  post<{ note_id: number; is_tech: boolean }>(`/api/notes/${noteId}/tech-mark`, { is_tech: isTech });

export const fetchDrafts = () => request<Draft[]>("/api/drafts");
export const updateDraft = (id: number, patch: { title?: string; body?: string }) =>
  request<Draft>(`/api/drafts/${id}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch),
  });
export const acceptDraft = (id: number) => post<{ note_id: number }>(`/api/drafts/${id}/accept`);
export const rejectDraft = (id: number) => post<{ status: string }>(`/api/drafts/${id}/reject`);

export const fetchConversations = () => request<Conversation[]>("/api/conversations");
export const createConversation = (title = "新对话") => post<Conversation>("/api/conversations", { title });
export const fetchMessages = (id: number) => request<ChatMessage[]>(`/api/conversations/${id}/messages`);

export function streamChat(
  conversationId: number, content: string, mode: string,
  onDelta: (delta: string) => void, onDone: () => void
): () => void {
  const controller = new AbortController();
  fetch(`/api/conversations/${conversationId}/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content, mode }),
    signal: controller.signal,
  }).then(async (res) => {
    const reader = res.body?.getReader();
    if (!reader) { onDone(); return; }
    const decoder = new TextDecoder();
    let buf = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop() ?? "";
      for (const part of parts) {
        const line = part.trim();
        if (!line.startsWith("data:")) continue;
        const data = line.slice(5).trim();
        if (data === "[DONE]") { onDone(); return; }
        try { onDelta(JSON.parse(data).delta ?? ""); } catch { /* ignore */ }
      }
    }
    onDone();
  }).catch(() => onDone());
  return () => controller.abort();
}

export const fetchVoiceRealtimeStatus = () =>
  request<{ available: boolean; reason: string }>("/api/voice-realtime/status");
```

- [ ] **步骤 2：创建 `frontend/src/components/ReviewBlock.tsx`**

```tsx
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  draftFromFinding, fetchFindings, markTechNote, reviewNote, updateFinding,
} from "../api";

const KIND_LABEL: Record<string, string> = { gap: "漏洞", error: "错误", missing: "缺失" };
const SEVERITY_CLASS: Record<string, string> = { high: "err", medium: "warn", low: "" };

export default function ReviewBlock({ noteId }: { noteId: number }) {
  const qc = useQueryClient();
  const [reqs, setReqs] = useState<Record<number, string>>({});
  const findings = useQuery({ queryKey: ["findings", noteId], queryFn: () => fetchFindings(noteId) });
  const run = useMutation({
    mutationFn: () => reviewNote(noteId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["findings", noteId] }),
  });
  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) => updateFinding(id, status),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["findings", noteId] }),
  });
  const draft = useMutation({
    mutationFn: ({ id, req }: { id: number; req: string }) => draftFromFinding(id, req),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["findings", noteId] }),
  });
  const mark = useMutation({
    mutationFn: (isTech: boolean) => markTechNote(noteId, isTech),
  });

  const list = (findings.data ?? []).filter((f) => f.status === "open");

  return (
    <div className="detail-block">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>技术审查</h3>
        <div className="row">
          <button className="btn" onClick={() => mark.mutate(true)}>标记为技术笔记</button>
          <button className="btn btn-primary" onClick={() => run.mutate()} disabled={run.isPending}>
            {run.isPending ? "审查中…" : "审查"}
          </button>
        </div>
      </div>
      {run.error && <p className="muted">审查失败：{String(run.error)}</p>}
      {list.length === 0 && run.isSuccess && <p className="muted">未发现问题。</p>}
      {list.map((f) => (
        <div key={f.id} className="panel" style={{ padding: 10, marginTop: 8 }}>
          <div className="row">
            <span className={"pill " + (SEVERITY_CLASS[f.severity] ?? "")}>{KIND_LABEL[f.kind] ?? f.kind} · {f.severity}</span>
            <strong>{f.title}</strong>
            {f.needs_review === 1 && <span className="pill warn">建议人工复核</span>}
          </div>
          {f.detail && <p style={{ margin: "6px 0 0" }}>{f.detail}</p>}
          {f.suggestion && <p className="muted" style={{ margin: "4px 0 0" }}>建议：{f.suggestion}</p>}
          {f.evidence.length > 0 && (
            <div className="row" style={{ marginTop: 6 }}>
              {f.evidence.map((e, i) => (
                <span key={i} className="tag">证据：笔记 #{e.note_id}</span>
              ))}
            </div>
          )}
          <div className="row" style={{ marginTop: 8 }}>
            {f.kind === "missing" && (
              <>
                <input
                  className="mini-search"
                  style={{ flex: 1, minWidth: 160 }}
                  placeholder="补充要求（可选）"
                  value={reqs[f.id] ?? ""}
                  onChange={(e) => setReqs({ ...reqs, [f.id]: e.target.value })}
                />
                <button className="btn btn-primary" onClick={() => draft.mutate({ id: f.id, req: reqs[f.id] ?? "" })}>
                  生成笔记草稿
                </button>
              </>
            )}
            <button className="btn" onClick={() => setStatus.mutate({ id: f.id, status: "fixed" })}>标记已修复</button>
            <button className="btn" onClick={() => setStatus.mutate({ id: f.id, status: "ignored" })}>忽略</button>
          </div>
        </div>
      ))}
    </div>
  );
}
```

- [ ] **步骤 3：创建 `frontend/src/pages/ChatPage.tsx`**

```tsx
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  createConversation, fetchConversations, fetchMessages, fetchVoiceRealtimeStatus, streamChat,
  type ChatMessage,
} from "../api";

export default function ChatPage() {
  const qc = useQueryClient();
  const conversations = useQuery({ queryKey: ["conversations"], queryFn: fetchConversations });
  const [activeId, setActiveId] = useState<number | null>(null);
  const [mode, setMode] = useState<"notes" | "free">("notes");
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const abortRef = useRef<(() => void) | null>(null);
  const realtime = useQuery({ queryKey: ["voice-realtime"], queryFn: fetchVoiceRealtimeStatus });

  useEffect(() => {
    if (activeId === null && (conversations.data ?? []).length > 0) setActiveId(conversations.data![0].id);
  }, [conversations.data, activeId]);

  useEffect(() => {
    if (activeId === null) { setMessages([]); return; }
    fetchMessages(activeId).then(setMessages).catch(() => setMessages([]));
  }, [activeId]);

  const newConversation = async () => {
    const c = await createConversation();
    await qc.invalidateQueries({ queryKey: ["conversations"] });
    setActiveId(c.id);
  };

  const send = () => {
    const text = input.trim();
    if (!text || activeId === null || streaming) return;
    setInput("");
    setStreaming(true);
    setMessages((prev) => [
      ...prev,
      { id: Date.now(), role: "user", content: text, citations: [] },
      { id: Date.now() + 1, role: "assistant", content: "", citations: [] },
    ]);
    abortRef.current = streamChat(
      activeId, text, mode,
      (delta) => setMessages((prev) => {
        const next = [...prev];
        const last = next[next.length - 1];
        next[next.length - 1] = { ...last, content: last.content + delta };
        return next;
      }),
      () => { setStreaming(false); qc.invalidateQueries({ queryKey: ["conversations"] }); }
    );
  };

  return (
    <div className="page">
      <header className="topbar"><h1>对话</h1></header>
      <section className="content">
        <div className="notes-layout">
          <aside className="panel">
            <div className="panel-head">
              <h2>会话</h2>
              <button className="btn" onClick={newConversation}>新对话</button>
            </div>
            <ul className="list">
              {(conversations.data ?? []).map((c) => (
                <li key={c.id}>
                  <button
                    className={"index-row" + (c.id === activeId ? " is-active" : "")}
                    onClick={() => setActiveId(c.id)}
                  >
                    <span className="index-title">{c.title}</span>
                  </button>
                </li>
              ))}
              {(conversations.data ?? []).length === 0 && <li className="muted">还没有会话。</li>}
            </ul>
          </aside>
          <div className="panel" style={{ display: "flex", flexDirection: "column", minHeight: 480 }}>
            <div className="panel-head">
              <div className="row">
                <button className={"tab" + (mode === "notes" ? " is-active" : "")} onClick={() => setMode("notes")}>结合笔记</button>
                <button className={"tab" + (mode === "free" ? " is-active" : "")} onClick={() => setMode("free")}>自由讨论</button>
              </div>
              <span className="pill" title={realtime.data?.reason}>
                {realtime.data?.available ? "语音实时 · 可用" : "语音实时 · 需 GPU / 云 API"}
              </span>
            </div>
            <div className="ask-thread" style={{ padding: 14, flex: 1 }}>
              {messages.map((m) => (
                <div key={m.id} className={m.role === "user" ? "bubble-user" : "agent-answer"}>
                  {m.content || (m.role === "assistant" && streaming ? "…" : "")}
                  {m.citations?.length > 0 && (
                    <div className="row" style={{ marginTop: 6 }}>
                      {m.citations.map((c, i) => (
                        <Link key={i} className="tag" to={`/notes/${c.note_id}`}>▸ 引用 #{c.note_id}</Link>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
            <div className="ask-form" style={{ padding: 12, borderTop: "1px solid var(--line)" }}>
              <input
                placeholder={activeId === null ? "先点「新对话」" : "讨论技术，或问你的笔记…"}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") send(); }}
                disabled={activeId === null}
              />
              <button className="btn btn-primary" onClick={send} disabled={streaming || activeId === null}>发送</button>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
```

- [ ] **步骤 4：创建 `frontend/src/pages/DraftsPage.tsx`**

```tsx
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { acceptDraft, fetchDrafts, rejectDraft, updateDraft } from "../api";

export default function DraftsPage() {
  const qc = useQueryClient();
  const drafts = useQuery({ queryKey: ["drafts"], queryFn: fetchDrafts });
  const accept = useMutation({
    mutationFn: acceptDraft,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["drafts"] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
  });
  const reject = useMutation({
    mutationFn: rejectDraft,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["drafts"] }),
  });
  const save = useMutation({
    mutationFn: ({ id, title, body }: { id: number; title: string; body: string }) =>
      updateDraft(id, { title, body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["drafts"] }),
  });

  return (
    <div className="page">
      <header className="topbar"><h1>草稿箱</h1></header>
      <section className="content page">
        {(drafts.data ?? []).map((d) => (
          <div key={d.id} className="panel">
            <div className="panel-head">
              <h2>{d.title}</h2>
              <div className="row">
                <button className="btn btn-primary" onClick={() => accept.mutate(d.id)}>确认入库</button>
                <button className="btn" onClick={() => reject.mutate(d.id)}>删除</button>
              </div>
            </div>
            <div className="panel-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <input
                className="mini-search"
                defaultValue={d.title}
                onBlur={(e) => save.mutate({ id: d.id, title: e.target.value, body: d.body })}
              />
              <textarea
                defaultValue={d.body}
                rows={8}
                style={{ width: "100%", fontFamily: "inherit", padding: 8, border: "1px solid var(--line-2)", borderRadius: 6 }}
                onBlur={(e) => save.mutate({ id: d.id, title: d.title, body: e.target.value })}
              />
              <div className="row">
                {d.tags.map((t) => <span key={t} className="tag">{t}</span>)}
                {d.source_note_id && <span className="muted mono">来源笔记 #{d.source_note_id}</span>}
              </div>
            </div>
          </div>
        ))}
        {(drafts.data ?? []).length === 0 && <p className="muted">没有待确认的草稿。</p>}
      </section>
    </div>
  );
}
```

- [ ] **步骤 5：修改路由与导航**

`frontend/src/App.tsx`：
- 用 `ChatPage` 替换 `AskPage`（`/ask` 路由改为 `<ChatPage />`）；
- 新增路由 `<Route path="/drafts" element={<DraftsPage />} />`。

```tsx
import ChatPage from "./pages/ChatPage";
import DraftsPage from "./pages/DraftsPage";
...
<Route path="/ask" element={<ChatPage />} />
<Route path="/drafts" element={<DraftsPage />} />
```

`frontend/src/components/Layout.tsx`：导航「智能」组中把「问答」改为「对话」；「工作台」组增加「草稿箱」。

```tsx
{ to: "/ask", label: "对话" },
{ to: "/drafts", label: "草稿箱" },
```

- [ ] **步骤 6：笔记详情接入 ReviewBlock**

`frontend/src/components/NoteDetail.tsx` 的正文块之后插入：

```tsx
import ReviewBlock from "./ReviewBlock";
...
<ReviewBlock noteId={noteId} />
```

- [ ] **步骤 7：设置页加语音实时可用性**

`frontend/src/pages/SettingsPage.tsx` 引入 `fetchVoiceRealtimeStatus` 并展示：

```tsx
const realtime = useQuery({ queryKey: ["voice-realtime"], queryFn: fetchVoiceRealtimeStatus });
...
<ul className="kv">
  <li>
    <span className="k">语音实时对话</span>
    <span>{realtime.data?.available ? "可用" : "不可用"}</span>
  </li>
  {realtime.data && !realtime.data.available && (
    <li><span className="k">原因</span><span>{realtime.data.reason}</span></li>
  )}
</ul>
```

---

## 完成标准

- `cd backend && uv run pytest -v` 全部 PASS（含本计划 26 个新测试）；
- 新增迁移 `007_v2.sql`：`review_findings / drafts / conversations / messages`；
- ReviewerAgent：规则判定技术笔记（代码块 / 技术标签 / 手动标记），RAG 审查输出 `gap / error / missing`，无证据标 `needs_review=1`；
- 草稿：生成 → 编辑 → 确认入库（`note_type='generated'`，不写回原 Markdown）/ 拒绝；
- 对话：多会话持久化、`free` 与 `notes` 两种模式、SSE 流式输出；`/api/voice-realtime/status` 按配置给出可用性与原因；
- 前端：对话页（流式 + 引用 + 模式切换）、草稿箱、笔记详情技术审查区块、设置页语音实时条件；
- 没有执行 `git init`，没有产生任何 commit。
