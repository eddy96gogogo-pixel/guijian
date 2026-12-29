# 04 · 整理管线 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法跟踪进度。
> **注意：不执行 `git init`，不提交代码。**

**目标：** 实现快速整理（FTS5 索引、向量化、双链解析）与深度整理（LLM 摘要 / 标签 / 待办抽取），并把两者接进后台任务队列与进度查询。

**架构：** 迁移 `004_organize.sql` 建 `chunks_fts`（FTS5 trigram）、`chunk_vectors`、`note_derived`、`note_links`、`todos`、`jobs` 表；`indexing.py` 建索引；`search.py` 做关键词检索（短查询回退 LIKE）、向量检索（纯 Python 余弦，无原生依赖；接口留出后续切 sqlite-vec）与 RRF 混合检索；`organize.py` 编排快速整理；`deep_organize.py` 用 Pydantic 结构化输出抽取摘要/标签/待办；`jobs.py` 提供任务表与执行器；`api_organize.py` 暴露接口。

**技术栈：** Python 3.12 + sqlite3（FTS5 trigram）+ pydantic + FastAPI + pytest。

**依赖：** 无新增第三方依赖。Embedding / LLM 通过函数参数注入，测试使用假实现，不联网。

**前置：** 计划 01~03 已完成。

---

## 文件结构

```
backend/
  migrations/
    004_organize.sql       # chunks_fts / chunk_vectors / note_derived / note_links / todos / jobs
  app/
    indexing.py            # FTS 索引写入
    search.py              # keyword / vector / hybrid(RRF)
    organize.py            # 快速整理编排 + 双链解析
    deep_organize.py       # 深度整理（LLM 结构化抽取）
    jobs.py                # jobs 表与执行器
    api_organize.py        # /api/organize/*、/api/jobs、/api/search、/api/todos
    main.py                # 修改：注册 api_organize 路由
  tests/
    test_indexing.py
    test_search.py
    test_organize.py
    test_deep_organize.py
    test_jobs.py
    test_api_organize.py
```

---

## 任务 1：迁移与索引写入

**文件：**
- 创建：`backend/migrations/004_organize.sql`
- 创建：`backend/app/indexing.py`
- 测试：`backend/tests/test_indexing.py`

- [ ] **步骤 1：创建 `backend/migrations/004_organize.sql`**

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text,
  heading,
  tokenize='trigram'
);

CREATE TABLE IF NOT EXISTS chunk_vectors (
  chunk_id INTEGER PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE,
  model TEXT NOT NULL,
  dim INTEGER NOT NULL,
  vector BLOB NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS note_derived (
  note_id INTEGER PRIMARY KEY REFERENCES notes(id) ON DELETE CASCADE,
  summary TEXT NOT NULL DEFAULT '',
  bullets_json TEXT NOT NULL DEFAULT '[]',
  tags_json TEXT NOT NULL DEFAULT '[]',
  model TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS note_links (
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  target_note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  PRIMARY KEY (note_id, target_note_id)
);

CREATE TABLE IF NOT EXISTS todos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  due TEXT,
  source_time REAL,
  done INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending',
  progress INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_todos_note ON todos(note_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
```

- [ ] **步骤 2：创建 `backend/app/indexing.py`**

```python
from __future__ import annotations

import sqlite3


def delete_note_fts(conn: sqlite3.Connection, note_id: int) -> None:
    conn.execute(
        "DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE note_id = ?)",
        (note_id,),
    )


def index_note_fts(conn: sqlite3.Connection, note_id: int) -> int:
    """把一条笔记的所有 chunks 写入 FTS5（先删旧条目）。返回写入条数。"""
    delete_note_fts(conn, note_id)
    rows = conn.execute(
        "SELECT id, text, heading FROM chunks WHERE note_id = ? ORDER BY idx",
        (note_id,),
    ).fetchall()
    conn.executemany(
        "INSERT INTO chunks_fts(rowid, text, heading) VALUES (?, ?, ?)",
        [(r["id"], r["text"], r["heading"] or "") for r in rows],
    )
    return len(rows)


def rebuild_all_fts(conn: sqlite3.Connection) -> int:
    """全量重建 FTS 索引：清空后按 chunks 表重灌。返回写入条数。"""
    conn.execute("DELETE FROM chunks_fts")
    rows = conn.execute("SELECT id, text, heading FROM chunks ORDER BY id").fetchall()
    conn.executemany(
        "INSERT INTO chunks_fts(rowid, text, heading) VALUES (?, ?, ?)",
        [(r["id"], r["text"], r["heading"] or "") for r in rows],
    )
    conn.commit()
    return len(rows)
```

- [ ] **步骤 3：编写 `backend/tests/test_indexing.py`**

```python
from app import db, indexing
from app.markdown.sync import sync_source
from app import repo


def _conn_with_note(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n## 风险\n支付回调重试还没验证。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    note_id = repo.list_notes(conn)[0]["id"]
    return conn, note_id


def test_index_note_fts_writes_chunks(tmp_path):
    conn, note_id = _conn_with_note(tmp_path)

    count = indexing.index_note_fts(conn, note_id)
    conn.commit()

    assert count == 2
    hits = conn.execute(
        "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?", ('"支付回调"',)
    ).fetchall()
    assert len(hits) == 1


def test_reindex_replaces_old_entries(tmp_path):
    conn, note_id = _conn_with_note(tmp_path)
    indexing.index_note_fts(conn, note_id)
    indexing.index_note_fts(conn, note_id)
    conn.commit()

    total = conn.execute("SELECT COUNT(*) AS c FROM chunks_fts").fetchone()["c"]
    assert total == 2


def test_rebuild_all_fts(tmp_path):
    conn, note_id = _conn_with_note(tmp_path)

    count = indexing.rebuild_all_fts(conn)
    hits = conn.execute(
        "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?", ('"风险"',)
    ).fetchall()

    assert count == 2
    assert len(hits) >= 1
```

- [ ] **步骤 4：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_indexing.py -v
```
预期：3 个测试 PASS。

---

## 任务 2：检索（关键词 / 向量 / 混合）

**文件：**
- 创建：`backend/app/search.py`
- 测试：`backend/tests/test_search.py`

- [ ] **步骤 1：创建 `backend/app/search.py`**

```python
from __future__ import annotations

import array
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

RRF_K = 60


@dataclass
class SearchHit:
    note_id: int
    chunk_id: int
    score: float
    snippet: str
    heading: str | None


def _escape_fts(query: str) -> str:
    return '"' + query.replace('"', '""') + '"'


def keyword_search(
    conn: sqlite3.Connection, query: str, limit: int = 10
) -> list[SearchHit]:
    """FTS5 trigram 检索；查询长度 < 3 时 trigram 无法命中，回退到 LIKE。"""
    query = query.strip()
    if not query:
        return []
    if len(query) >= 3:
        rows = conn.execute(
            """SELECT c.id AS chunk_id, c.note_id AS note_id, c.text AS text,
                      c.heading AS heading, bm25(chunks_fts) AS score
               FROM chunks_fts
               JOIN chunks c ON c.id = chunks_fts.rowid
               WHERE chunks_fts MATCH ?
               ORDER BY score
               LIMIT ?""",
            (_escape_fts(query), limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT id AS chunk_id, note_id, text, heading, 0.0 AS score
               FROM chunks
               WHERE text LIKE ? OR heading LIKE ?
               ORDER BY id
               LIMIT ?""",
            (f"%{query}%", f"%{query}%", limit),
        ).fetchall()
    return [
        SearchHit(
            note_id=int(r["note_id"]),
            chunk_id=int(r["chunk_id"]),
            score=float(r["score"]),
            snippet=str(r["text"])[:200],
            heading=r["heading"],
        )
        for r in rows
    ]


def _to_blob(vector: list[float]) -> bytes:
    return array.array("f", vector).tobytes()


def _from_blob(blob: bytes) -> array.array:
    a = array.array("f")
    a.frombytes(blob)
    return a


def _cosine(a: array.array, b: array.array) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def save_chunk_vector(
    conn: sqlite3.Connection,
    chunk_id: int,
    model: str,
    vector: list[float],
) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute(
        """INSERT INTO chunk_vectors (chunk_id, model, dim, vector, updated_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(chunk_id) DO UPDATE SET
               model = excluded.model, dim = excluded.dim,
               vector = excluded.vector, updated_at = excluded.updated_at""",
        (chunk_id, model, len(vector), _to_blob(vector), now),
    )


def vector_search(
    conn: sqlite3.Connection,
    query_vector: list[float],
    limit: int = 10,
    model: str | None = None,
) -> list[SearchHit]:
    """向量检索：纯 Python 余弦（个人笔记量级下足够快，无原生依赖）。

    后续可替换为 sqlite-vec，接口保持不变。
    """
    sql = (
        "SELECT v.chunk_id AS chunk_id, v.vector AS vector, c.note_id AS note_id, "
        "c.text AS text, c.heading AS heading "
        "FROM chunk_vectors v JOIN chunks c ON c.id = v.chunk_id"
    )
    params: tuple = ()
    if model is not None:
        sql += " WHERE v.model = ?"
        params = (model,)
    rows = conn.execute(sql, params).fetchall()
    q = array.array("f", query_vector)
    scored = []
    for r in rows:
        vec = _from_blob(r["vector"])
        if len(vec) != len(q):
            continue
        scored.append((_cosine(q, vec), r))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        SearchHit(
            note_id=int(r["note_id"]),
            chunk_id=int(r["chunk_id"]),
            score=score,
            snippet=str(r["text"])[:200],
            heading=r["heading"],
        )
        for score, r in scored[:limit]
    ]


def hybrid_search(
    conn: sqlite3.Connection,
    query: str,
    embed_fn: Callable[[str], list[float]],
    limit: int = 10,
) -> list[SearchHit]:
    """FTS + 向量检索，用 RRF 融合；任一腿失败时退化为另一腿。"""
    keyword_hits: list[SearchHit] = []
    vector_hits: list[SearchHit] = []
    try:
        keyword_hits = keyword_search(conn, query, limit=limit * 2)
    except sqlite3.Error:
        keyword_hits = []
    try:
        query_vec = embed_fn(query)
        if query_vec:
            vector_hits = vector_search(conn, query_vec, limit=limit * 2)
    except Exception:
        vector_hits = []

    scores: dict[int, float] = {}
    meta: dict[int, SearchHit] = {}
    for hits in (keyword_hits, vector_hits):
        for rank, hit in enumerate(hits, start=1):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (RRF_K + rank)
            meta.setdefault(hit.chunk_id, hit)

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:limit]
    return [
        SearchHit(
            note_id=meta[cid].note_id,
            chunk_id=cid,
            score=score,
            snippet=meta[cid].snippet,
            heading=meta[cid].heading,
        )
        for cid, score in ranked
    ]
```

- [ ] **步骤 2：编写 `backend/tests/test_search.py`**

```python
from app import db, indexing, repo, search
from app.markdown.sync import sync_source


def _conn(tmp_path, texts):
    conn = db.connect(tmp_path / "s.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    for i, (title, body) in enumerate(texts):
        (vault / f"n{i}.md").write_text(f"# {title}\n\n{body}", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    indexing.rebuild_all_fts(conn)
    return conn


def test_keyword_search_hits_chinese_query(tmp_path):
    conn = _conn(
        tmp_path,
        [("风险", "支付回调重试还没验证"), ("其他", "今天天气不错")],
    )
    hits = search.keyword_search(conn, "支付回调")
    assert len(hits) == 1
    assert "支付回调" in hits[0].snippet


def test_keyword_search_short_query_falls_back_to_like(tmp_path):
    conn = _conn(tmp_path, [("风险", "支付回调重试还没验证")])
    hits = search.keyword_search(conn, "风险")
    assert len(hits) >= 1


def test_keyword_search_empty_returns_empty(tmp_path):
    conn = _conn(tmp_path, [("风险", "内容")])
    assert search.keyword_search(conn, "  ") == []


def test_vector_search_ranks_by_cosine(tmp_path):
    conn = _conn(tmp_path, [("A", "支付回调重试"), ("B", "今天天气不错")])
    chunks = conn.execute("SELECT id FROM chunks ORDER BY id").fetchall()
    search.save_chunk_vector(conn, chunks[0]["id"], "m", [1.0, 0.0])
    search.save_chunk_vector(conn, chunks[1]["id"], "m", [0.0, 1.0])
    conn.commit()

    hits = search.vector_search(conn, [0.9, 0.1], limit=2)

    assert hits[0].chunk_id == chunks[0]["id"]


def test_hybrid_search_fuses_both_legs(tmp_path):
    conn = _conn(tmp_path, [("A", "支付回调重试"), ("B", "支付相关说明")])
    chunks = conn.execute("SELECT id, note_id FROM chunks ORDER BY id").fetchall()
    search.save_chunk_vector(conn, chunks[0]["id"], "m", [1.0, 0.0])
    search.save_chunk_vector(conn, chunks[1]["id"], "m", [0.7, 0.7])
    conn.commit()

    def fake_embed(text):
        return [1.0, 0.0]

    hits = search.hybrid_search(conn, "支付", fake_embed, limit=5)
    assert len(hits) == 2
    assert hits[0].chunk_id == chunks[0]["id"]


def test_hybrid_search_survives_embed_failure(tmp_path):
    conn = _conn(tmp_path, [("A", "支付回调重试")])

    def broken_embed(text):
        raise RuntimeError("embedding model down")

    hits = search.hybrid_search(conn, "支付回调", broken_embed, limit=5)
    assert len(hits) == 1
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_search.py -v
```
预期：6 个测试 PASS。

---

## 任务 3：向量化与快速整理

**文件：**
- 创建：`backend/app/organize.py`
- 测试：`backend/tests/test_organize.py`

- [ ] **步骤 1：创建 `backend/app/organize.py`**

```python
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from . import indexing, search

EmbedFn = Callable[[str], list[float]]


@dataclass
class FastOrganizeResult:
    notes_indexed: int = 0
    chunks_indexed: int = 0
    chunks_embedded: int = 0
    links_resolved: int = 0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def embed_note_chunks(
    conn: sqlite3.Connection,
    note_id: int,
    embed_fn: EmbedFn,
    model: str,
) -> int:
    """为一条笔记里还没有向量的 chunks 生成向量。返回新生成的条数。"""
    rows = conn.execute(
        """SELECT c.id AS id, c.text AS text FROM chunks c
           LEFT JOIN chunk_vectors v ON v.chunk_id = c.id
           WHERE c.note_id = ? AND (v.chunk_id IS NULL OR v.model != ?)
           ORDER BY c.id""",
        (note_id, model),
    ).fetchall()
    count = 0
    for r in rows:
        vector = embed_fn(str(r["text"]))
        if not vector:
            continue
        search.save_chunk_vector(conn, int(r["id"]), model, vector)
        count += 1
    return count


def resolve_links(conn: sqlite3.Connection) -> int:
    """把 links.target_title 解析到实际笔记（按标题精确匹配，忽略大小写；再按文件名 stem 匹配）。"""
    conn.execute("DELETE FROM note_links")
    rows = conn.execute(
        """SELECT l.note_id AS note_id, l.target_title AS target, n.id AS target_id
           FROM links l
           JOIN notes n ON n.deleted_at IS NULL AND (
                lower(n.title) = lower(l.target_title)
                OR lower(n.rel_path) = lower(l.target_title) || '.md'
                OR lower(n.rel_path) = lower(l.target_title) || '.markdown'
           )
           WHERE l.note_id != n.id"""
    ).fetchall()
    conn.executemany(
        "INSERT OR IGNORE INTO note_links (note_id, target_note_id) VALUES (?, ?)",
        [(int(r["note_id"]), int(r["target_id"])) for r in rows],
    )
    return len(rows)


def fast_organize(
    conn: sqlite3.Connection,
    *,
    embed_fn: EmbedFn | None = None,
    embedding_model: str = "bge-small-zh",
    note_ids: list[int] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> FastOrganizeResult:
    """快速整理（不调用 LLM）：FTS 索引 + 向量化 + 双链解析。

    只处理未删除且未整理过（indexed_at IS NULL）的笔记；note_ids 可指定子集。
    """
    result = FastOrganizeResult()
    if note_ids is None:
        rows = conn.execute(
            "SELECT id FROM notes WHERE deleted_at IS NULL AND indexed_at IS NULL ORDER BY id"
        ).fetchall()
        target_ids = [int(r["id"]) for r in rows]
    else:
        target_ids = list(note_ids)
    total = len(target_ids)

    for done, note_id in enumerate(target_ids, start=1):
        result.chunks_indexed += indexing.index_note_fts(conn, note_id)
        result.notes_indexed += 1
        if embed_fn is not None:
            result.chunks_embedded += embed_note_chunks(
                conn, note_id, embed_fn, embedding_model
            )
        conn.execute("UPDATE notes SET indexed_at = ? WHERE id = ?", (_now(), note_id))
        conn.commit()
        if progress is not None:
            progress(done, total)

    result.links_resolved = resolve_links(conn)
    conn.commit()
    return result
```

- [ ] **步骤 2：编写 `backend/tests/test_organize.py`**

```python
from app import db, indexing, organize, repo
from app.markdown.sync import sync_source


def _setup(tmp_path):
    conn = db.connect(tmp_path / "o.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n见 [[发布复盘]]。", encoding="utf-8")
    (vault / "b.md").write_text("# 发布复盘\n\n支付回调重试还没验证。", encoding="utf-8")
    source_id = repo.upsert_source(conn, str(vault))
    sync_source(conn, source_id, vault)
    return conn, vault


def test_fast_organize_indexes_and_resolves_links(tmp_path):
    conn, _ = _setup(tmp_path)

    result = organize.fast_organize(conn)

    assert result.notes_indexed == 2
    assert result.chunks_indexed == 2
    assert result.links_resolved == 1
    rows = conn.execute("SELECT note_id, target_note_id FROM note_links").fetchall()
    assert len(rows) == 1
    assert conn.execute("SELECT COUNT(*) AS c FROM notes WHERE indexed_at IS NULL").fetchone()["c"] == 0


def test_fast_organize_embeds_with_injected_fn(tmp_path):
    conn, _ = _setup(tmp_path)
    calls = []

    def fake_embed(text):
        calls.append(text)
        return [0.5, 0.5]

    result = organize.fast_organize(conn, embed_fn=fake_embed, embedding_model="m1")

    assert result.chunks_embedded == 2
    assert len(calls) == 2
    assert conn.execute("SELECT COUNT(*) AS c FROM chunk_vectors WHERE model='m1'").fetchone()["c"] == 2


def test_fast_organize_skips_already_indexed(tmp_path):
    conn, _ = _setup(tmp_path)
    organize.fast_organize(conn)

    result = organize.fast_organize(conn)

    assert result.notes_indexed == 0


def test_embed_note_chunks_reembeds_when_model_changes(tmp_path):
    conn, _ = _setup(tmp_path)
    organize.fast_organize(conn, embed_fn=lambda t: [1.0], embedding_model="m1")
    note_id = conn.execute("SELECT id FROM notes ORDER BY id LIMIT 1").fetchone()["id"]

    count = organize.embed_note_chunks(conn, note_id, lambda t: [2.0], "m2")

    assert count == 1
    row = conn.execute(
        "SELECT model FROM chunk_vectors WHERE chunk_id IN (SELECT id FROM chunks WHERE note_id=?)",
        (note_id,),
    ).fetchone()
    assert row["model"] == "m2"
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_organize.py -v
```
预期：4 个测试 PASS。

---

## 任务 4：深度整理（LLM 结构化抽取）

**文件：**
- 创建：`backend/app/deep_organize.py`
- 测试：`backend/tests/test_deep_organize.py`

- [ ] **步骤 1：创建 `backend/app/deep_organize.py`**

```python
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
```

- [ ] **步骤 2：编写 `backend/tests/test_deep_organize.py`**

```python
import json

import pytest

from app import db, deep_organize, repo


def _conn(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, body, word_count,
               file_mtime, updated_at)
           VALUES (1, 1, 'a.md', 'h', '上线计划', '支付回调重试还没验证，周五前确认灰度名单。', 20, 0, 'now')"""
    )
    conn.commit()
    return conn


def test_build_messages_contains_title_and_body(tmp_path):
    msgs = deep_organize.build_messages("标题A", "正文B")
    assert msgs[0]["role"] == "system"
    assert "JSON" in msgs[0]["content"]
    assert "标题A" in msgs[1]["content"] and "正文B" in msgs[1]["content"]


def test_organize_note_deep_saves_derived_and_todos(tmp_path):
    conn = _conn(tmp_path)
    payload = {
        "summary": "上线前要验证支付回调",
        "bullets": ["支付回调未验证", "灰度名单待确认"],
        "tags": ["上线", "风险"],
        "todos": [{"text": "验证支付回调重试", "due": "明天"}],
    }

    result = deep_organize.organize_note_deep(
        conn, 1, lambda msgs: json.dumps(payload, ensure_ascii=False), model_name="test-llm"
    )

    assert result.summary == "上线前要验证支付回调"
    derived = conn.execute("SELECT * FROM note_derived WHERE note_id = 1").fetchone()
    assert derived["summary"] == "上线前要验证支付回调"
    assert json.loads(derived["tags_json"]) == ["上线", "风险"]
    todos = conn.execute("SELECT text, due FROM todos WHERE note_id = 1").fetchall()
    assert [(t["text"], t["due"]) for t in todos] == [("验证支付回调重试", "明天")]
    assert conn.execute("SELECT deep_status FROM notes WHERE id = 1").fetchone()["deep_status"] == "done"


def test_organize_note_deep_marks_failed_on_bad_json(tmp_path):
    conn = _conn(tmp_path)

    with pytest.raises(Exception):
        deep_organize.organize_note_deep(conn, 1, lambda msgs: "不是 JSON")

    assert conn.execute("SELECT deep_status FROM notes WHERE id = 1").fetchone()["deep_status"] == "failed"


def test_organize_note_deep_missing_note_raises(tmp_path):
    conn = _conn(tmp_path)
    with pytest.raises(ValueError):
        deep_organize.organize_note_deep(conn, 999, lambda msgs: "{}")
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_deep_organize.py -v
```
预期：4 个测试 PASS。

---

## 任务 5：任务队列

**文件：**
- 创建：`backend/app/jobs.py`
- 测试：`backend/tests/test_jobs.py`

- [ ] **步骤 1：创建 `backend/app/jobs.py`**

```python
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

JobHandler = Callable[[sqlite3.Connection, dict, "Job"], None]


@dataclass
class Job:
    id: int
    kind: str
    payload: dict
    status: str
    progress: int
    total: int
    error: str | None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def enqueue(conn: sqlite3.Connection, kind: str, payload: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO jobs (kind, payload_json, status, created_at) VALUES (?, ?, 'pending', ?)",
        (kind, json.dumps(payload or {}, ensure_ascii=False), _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def _row_to_job(row: sqlite3.Row) -> Job:
    return Job(
        id=int(row["id"]),
        kind=row["kind"],
        payload=json.loads(row["payload_json"] or "{}"),
        status=row["status"],
        progress=int(row["progress"]),
        total=int(row["total"]),
        error=row["error"],
    )


def get_job(conn: sqlite3.Connection, job_id: int) -> Job | None:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _row_to_job(row) if row else None


def list_jobs(conn: sqlite3.Connection, limit: int = 20) -> list[Job]:
    rows = conn.execute(
        "SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [_row_to_job(r) for r in rows]


def update_progress(conn: sqlite3.Connection, job_id: int, progress: int, total: int) -> None:
    conn.execute(
        "UPDATE jobs SET progress = ?, total = ? WHERE id = ?", (progress, total, job_id)
    )
    conn.commit()


def claim_next(conn: sqlite3.Connection) -> Job | None:
    row = conn.execute(
        "SELECT * FROM jobs WHERE status = 'pending' ORDER BY id LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    conn.execute(
        "UPDATE jobs SET status = 'running', started_at = ? WHERE id = ?",
        (_now(), row["id"]),
    )
    conn.commit()
    return get_job(conn, int(row["id"]))


def run_pending(
    conn: sqlite3.Connection,
    handlers: dict[str, JobHandler],
    *,
    limit: int | None = None,
) -> int:
    """按 FIFO 执行 pending 任务；失败置 failed 并记录 error，不中断后续任务。"""
    processed = 0
    while limit is None or processed < limit:
        job = claim_next(conn)
        if job is None:
            break
        handler = handlers.get(job.kind)
        try:
            if handler is None:
                raise ValueError(f"unknown job kind: {job.kind}")
            handler(conn, job.payload, job)
            conn.execute(
                "UPDATE jobs SET status = 'done', finished_at = ? WHERE id = ?",
                (_now(), job.id),
            )
        except Exception as exc:  # noqa: BLE001
            conn.execute(
                "UPDATE jobs SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
                (str(exc)[:500], _now(), job.id),
            )
        finally:
            conn.commit()
        processed += 1
    return processed
```

- [ ] **步骤 2：编写 `backend/tests/test_jobs.py`**

```python
from app import db, jobs


def _conn(tmp_path):
    conn = db.connect(tmp_path / "j.db")
    db.run_migrations(conn)
    return conn


def test_enqueue_and_get_job(tmp_path):
    conn = _conn(tmp_path)
    job_id = jobs.enqueue(conn, "fast_organize", {"source_id": 1})

    job = jobs.get_job(conn, job_id)

    assert job is not None
    assert job.kind == "fast_organize"
    assert job.status == "pending"
    assert job.payload == {"source_id": 1}


def test_run_pending_executes_handler_and_updates_progress(tmp_path):
    conn = _conn(tmp_path)
    job_id = jobs.enqueue(conn, "demo", {"n": 2})

    def handler(conn, payload, job):
        for i in range(payload["n"]):
            jobs.update_progress(conn, job.id, i + 1, payload["n"])

    processed = jobs.run_pending(conn, {"demo": handler})

    assert processed == 1
    job = jobs.get_job(conn, job_id)
    assert job.status == "done"
    assert (job.progress, job.total) == (2, 2)


def test_run_pending_marks_failed_on_error(tmp_path):
    conn = _conn(tmp_path)
    job_id = jobs.enqueue(conn, "bad", {})

    def handler(conn, payload, job):
        raise RuntimeError("boom")

    jobs.run_pending(conn, {"bad": handler})

    job = jobs.get_job(conn, job_id)
    assert job.status == "failed"
    assert "boom" in job.error


def test_run_pending_handles_unknown_kind(tmp_path):
    conn = _conn(tmp_path)
    job_id = jobs.enqueue(conn, "mystery", {})

    jobs.run_pending(conn, {})

    assert jobs.get_job(conn, job_id).status == "failed"


def test_run_pending_respects_limit_and_fifo(tmp_path):
    conn = _conn(tmp_path)
    first = jobs.enqueue(conn, "demo", {})
    second = jobs.enqueue(conn, "demo", {})
    seen = []

    def handler(conn, payload, job):
        seen.append(job.id)

    processed = jobs.run_pending(conn, {"demo": handler}, limit=1)

    assert processed == 1
    assert seen == [first]
    assert jobs.get_job(conn, first).status == "done"
    assert jobs.get_job(conn, second).status == "pending"
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_jobs.py -v
```
预期：5 个测试 PASS。

---

## 任务 6：API 接入

**文件：**
- 创建：`backend/app/api_organize.py`
- 修改：`backend/app/main.py`
- 测试：`backend/tests/test_api_organize.py`

- [ ] **步骤 1：创建 `backend/app/api_organize.py`**

```python
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import db, deep_organize, jobs, organize, repo, search

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


class FastOrganizeRequest(BaseModel):
    source_id: int | None = None
    note_ids: list[int] | None = None


class DeepOrganizeRequest(BaseModel):
    note_ids: list[int] | None = None


class SearchRequest(BaseModel):
    query: str
    limit: int = 10


@router.post("/organize/fast")
def organize_fast(request: Request, body: FastOrganizeRequest):
    conn = _conn(request)
    try:
        note_ids = body.note_ids
        if body.source_id is not None:
            rows = conn.execute(
                "SELECT id FROM notes WHERE source_id = ? AND deleted_at IS NULL",
                (body.source_id,),
            ).fetchall()
            note_ids = [int(r["id"]) for r in rows]
        result = organize.fast_organize(conn, note_ids=note_ids)
        return {
            "notes_indexed": result.notes_indexed,
            "chunks_indexed": result.chunks_indexed,
            "chunks_embedded": result.chunks_embedded,
            "links_resolved": result.links_resolved,
        }
    finally:
        conn.close()


@router.post("/organize/deep")
def organize_deep(request: Request, body: DeepOrganizeRequest):
    conn = _conn(request)
    try:
        if body.note_ids is None:
            rows = conn.execute(
                "SELECT id FROM notes WHERE deleted_at IS NULL AND deep_status = 'pending' ORDER BY id"
            ).fetchall()
            note_ids = [int(r["id"]) for r in rows]
        else:
            note_ids = list(body.note_ids)
        job_id = jobs.enqueue(conn, "deep_organize", {"note_ids": note_ids})
        return {"job_id": job_id, "note_count": len(note_ids)}
    finally:
        conn.close()


@router.get("/jobs")
def list_jobs(request: Request, limit: int = 20):
    conn = _conn(request)
    try:
        return [
            {
                "id": j.id,
                "kind": j.kind,
                "status": j.status,
                "progress": j.progress,
                "total": j.total,
                "error": j.error,
            }
            for j in jobs.list_jobs(conn, limit=limit)
        ]
    finally:
        conn.close()


@router.get("/jobs/{job_id}")
def get_job(request: Request, job_id: int):
    conn = _conn(request)
    try:
        job = jobs.get_job(conn, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="not found")
        return {
            "id": job.id,
            "kind": job.kind,
            "status": job.status,
            "progress": job.progress,
            "total": job.total,
            "error": job.error,
        }
    finally:
        conn.close()


@router.post("/search")
def search_notes(request: Request, body: SearchRequest):
    conn = _conn(request)
    try:
        hits = search.keyword_search(conn, body.query, limit=body.limit)
        return [
            {
                "note_id": h.note_id,
                "chunk_id": h.chunk_id,
                "score": h.score,
                "snippet": h.snippet,
                "heading": h.heading,
            }
            for h in hits
        ]
    finally:
        conn.close()


@router.get("/todos")
def list_todos(request: Request):
    conn = _conn(request)
    try:
        rows = conn.execute(
            """SELECT t.id, t.note_id, t.text, t.due, t.done, n.title AS note_title
               FROM todos t JOIN notes n ON n.id = t.note_id
               WHERE n.deleted_at IS NULL
               ORDER BY t.done, t.id"""
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
```

- [ ] **步骤 2：修改 `backend/app/main.py`，注册路由**

在 import 区增加：
```python
from .api_organize import router as organize_router
```

在 `create_app` 内、`app.include_router(notes_router)` 之后增加：
```python
    app.include_router(organize_router)
```

- [ ] **步骤 3：编写 `backend/tests/test_api_organize.py`**

```python
def _seed(client, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# 上线计划\n\n支付回调重试还没验证。", encoding="utf-8")
    (vault / "b.md").write_text("# 发布复盘\n\n见 [[上线计划]]。", encoding="utf-8")
    return client.post("/api/sources", json={"path": str(vault)}).json()


def test_fast_organize_endpoint(client, tmp_path):
    _seed(client, tmp_path)

    r = client.post("/api/organize/fast", json={})

    assert r.status_code == 200
    body = r.json()
    assert body["notes_indexed"] == 2
    assert body["links_resolved"] == 1


def test_search_endpoint_finds_note(client, tmp_path):
    _seed(client, tmp_path)
    client.post("/api/organize/fast", json={})

    r = client.post("/api/search", json={"query": "支付回调"})

    assert r.status_code == 200
    hits = r.json()
    assert len(hits) == 1
    assert "支付回调" in hits[0]["snippet"]


def test_deep_organize_enqueues_job(client, tmp_path):
    _seed(client, tmp_path)

    r = client.post("/api/organize/deep", json={})

    assert r.status_code == 200
    assert r.json()["note_count"] == 2
    jobs = client.get("/api/jobs").json()
    assert len(jobs) == 1
    assert jobs[0]["status"] == "pending"
    assert client.get(f"/api/jobs/{r.json()['job_id']}").json()["kind"] == "deep_organize"


def test_get_missing_job_404(client):
    assert client.get("/api/jobs/9999").status_code == 404


def test_todos_endpoint_empty_initially(client, tmp_path):
    _seed(client, tmp_path)
    assert client.get("/api/todos").json() == []
```

- [ ] **步骤 4：运行全部测试**

运行：
```bash
cd backend && uv run pytest -v
```
预期：计划 01~04 全部测试 PASS（9 + 18 + 36 + 本计划 27）。

---

## 完成标准

- `cd backend && uv run pytest -v` 全部 PASS；
- 迁移 `004_organize.sql` 建好 `chunks_fts / chunk_vectors / note_derived / note_links / todos / jobs`；
- 关键词检索支持中文（trigram），短查询（< 3 字）自动回退 LIKE；
- 向量检索与 RRF 混合检索可用，embedding 失败时退化为关键词检索；
- 快速整理：FTS 索引 + 向量化 + 双链解析，只处理未整理笔记，可指定笔记子集；
- 深度整理：Pydantic 结构化抽取摘要 / 要点 / 标签 / 待办，失败标记 `failed`；
- 任务队列：入队、认领、进度、失败记录、FIFO 与 limit；
- API：`POST /api/organize/fast`、`POST /api/organize/deep`（只入队，执行器留待模型接线后跑队列）、`GET /api/jobs`、`GET /api/jobs/{id}`、`POST /api/search`、`GET /api/todos`；
- 没有执行 `git init`，没有产生任何 commit。
