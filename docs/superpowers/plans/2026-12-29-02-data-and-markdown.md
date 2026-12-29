# 02 · 数据模型与 Markdown 只读接入 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法跟踪进度。
> **注意：不执行 `git init`，不提交代码。**

**目标：** 建立笔记数据模型（sources / notes / links / chunks），实现 Markdown 文件夹的只读扫描、解析与增量同步，并提供最小 API。

**架构：** 迁移 `002_notes.sql` 建表；`app/markdown/parser.py` 解析 frontmatter、标题、标签、`[[双链]]`，并按标题切块；`scanner.py` 过滤扫描文件并容错解码 UTF-8/GBK；`sync.py` 按「路径 + 内容哈希」做新增/修改/软删除，只读不改原文件；`repo.py` 封装读写；`api_notes.py` 暴露 REST 接口。

**技术栈：** Python 3.12 + uv + FastAPI + sqlite3 + PyYAML + pytest。依赖在计划 01 的 `backend/pyproject.toml` 基础上增加 `pyyaml`。

**前置：** 计划 01 已完成（`backend/app/config.py`、`backend/app/db.py`、`backend/app/main.py` 已存在）。

---

## 文件结构

```
backend/
  migrations/
    002_notes.sql          # sources / notes / links / chunks
  app/
    repo.py                # sources 与 notes 的读写封装
    api_notes.py           # /api/sources、/api/notes 路由
    main.py                # 修改：注册 api_notes 路由
    markdown/
      __init__.py
      parser.py            # frontmatter / 标题 / 标签 / 双链 / 切块
      scanner.py           # 扫描过滤 + 编码容错读取
      sync.py              # 增量同步
  tests/
    test_db_notes.py
    test_markdown_parser.py
    test_markdown_scanner.py
    test_markdown_sync.py
    test_api_notes.py
```

---

## 任务 1：数据表迁移

**文件：**
- 创建：`backend/migrations/002_notes.sql`
- 修改：`backend/pyproject.toml`（增加 `pyyaml`）
- 测试：`backend/tests/test_db_notes.py`

- [ ] **步骤 1：修改 `backend/pyproject.toml`，在 dependencies 增加 `"pyyaml>=6.0"`**

```toml
dependencies = [
    "fastapi>=0.115",
    "uvicorn>=0.30",
    "pyyaml>=6.0",
]
```

- [ ] **步骤 2：创建 `backend/migrations/002_notes.sql`**

```sql
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  path TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL DEFAULT 'markdown',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  last_synced_at TEXT
);

CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  rel_path TEXT NOT NULL,
  file_hash TEXT NOT NULL,
  title TEXT NOT NULL,
  note_type TEXT NOT NULL DEFAULT 'markdown',
  frontmatter_json TEXT NOT NULL DEFAULT '{}',
  tags_json TEXT NOT NULL DEFAULT '[]',
  body TEXT NOT NULL DEFAULT '',
  word_count INTEGER NOT NULL DEFAULT 0,
  file_mtime REAL NOT NULL,
  created_at TEXT,
  updated_at TEXT NOT NULL,
  indexed_at TEXT,
  deep_status TEXT NOT NULL DEFAULT 'pending',
  deleted_at TEXT,
  UNIQUE(source_id, rel_path)
);

CREATE INDEX IF NOT EXISTS idx_notes_source ON notes(source_id);
CREATE INDEX IF NOT EXISTS idx_notes_deleted ON notes(deleted_at);

CREATE TABLE IF NOT EXISTS links (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  target_title TEXT NOT NULL,
  UNIQUE(note_id, target_title)
);

CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  heading TEXT,
  text TEXT NOT NULL,
  char_start INTEGER NOT NULL,
  char_end INTEGER NOT NULL,
  UNIQUE(note_id, idx)
);
```

- [ ] **步骤 3：编写 `backend/tests/test_db_notes.py`**

```python
from app import db


def test_notes_migration_creates_tables(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    applied = db.run_migrations(conn)

    assert "002_notes.sql" in applied
    tables = {
        r["name"]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"sources", "notes", "links", "chunks"} <= tables


def test_notes_unique_source_path(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (path) VALUES ('/a')")
    try:
        conn.execute("INSERT INTO sources (path) VALUES ('/a')")
        raised = False
    except Exception:
        raised = True
    assert raised


def test_chunks_cascade_delete(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/a')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, word_count,
               file_mtime, updated_at)
           VALUES (1, 1, 'a.md', 'h', 't', 1, 0, 'now')"""
    )
    conn.execute(
        "INSERT INTO chunks (note_id, idx, text, char_start, char_end) VALUES (1, 0, 'x', 0, 1)"
    )
    conn.execute("DELETE FROM notes WHERE id = 1")
    assert conn.execute("SELECT COUNT(*) AS c FROM chunks").fetchone()["c"] == 0
```

- [ ] **步骤 4：安装依赖并运行测试**

运行：
```bash
cd backend && uv sync && uv run pytest tests/test_db_notes.py -v
```
预期：3 个测试 PASS。

---

## 任务 2：Markdown 解析器

**文件：**
- 创建：`backend/app/markdown/__init__.py`
- 创建：`backend/app/markdown/parser.py`
- 测试：`backend/tests/test_markdown_parser.py`

- [ ] **步骤 1：创建 `backend/app/markdown/__init__.py`（空文件）**

- [ ] **步骤 2：创建 `backend/app/markdown/parser.py`**

```python
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import yaml

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")
INLINE_TAG_RE = re.compile(r"(?<!\S)#([\w\u4e00-\u9fff][\w\u4e00-\u9fff-]*)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)


@dataclass
class Chunk:
    idx: int
    heading: str | None
    text: str
    char_start: int
    char_end: int


@dataclass
class ParsedNote:
    title: str
    frontmatter: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    body: str = ""
    chunks: list[Chunk] = field(default_factory=list)
    created_at: str | None = None


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    try:
        loaded = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        return {}, text
    if not isinstance(loaded, dict):
        return {}, text
    return loaded, text[m.end():]


def _extract_title(frontmatter: dict[str, Any], body: str, fallback_title: str) -> str:
    title = str(frontmatter.get("title") or "").strip()
    if title:
        return title
    for line in body.splitlines():
        hm = HEADING_RE.match(line)
        if hm and len(hm.group(1)) == 1:
            return hm.group(2).strip()
    return fallback_title


def _extract_tags(frontmatter: dict[str, Any], body: str) -> list[str]:
    tags: list[str] = []
    fm_tags = frontmatter.get("tags")
    if isinstance(fm_tags, str):
        fm_tags = [t for t in re.split(r"[,，\s]+", fm_tags) if t]
    if isinstance(fm_tags, list):
        for t in fm_tags:
            t = str(t).strip().lstrip("#")
            if t and t not in tags:
                tags.append(t)
    for tm in INLINE_TAG_RE.finditer(body):
        t = tm.group(1)
        if t not in tags:
            tags.append(t)
    return tags


def split_chunks(body: str) -> list[Chunk]:
    """按二级及以下标题切块；首个标题前的内容作为 heading=None 的块。"""
    chunks: list[Chunk] = []
    buf: list[str] = []
    heading: str | None = None
    start = 0
    pos = 0

    def flush(end: int) -> None:
        nonlocal buf, heading, start
        text = "".join(buf).strip()
        if text or heading:
            chunks.append(
                Chunk(
                    idx=len(chunks),
                    heading=heading,
                    text=text,
                    char_start=start,
                    char_end=end,
                )
            )
        buf = []

    for line in body.splitlines(keepends=True):
        line_start = pos
        pos += len(line)
        hm = HEADING_RE.match(line.rstrip("\n"))
        if hm and len(hm.group(1)) >= 2:
            flush(line_start)
            heading = hm.group(2).strip()
            start = line_start
            continue
        buf.append(line)
    flush(pos)

    if not chunks:
        chunks = [
            Chunk(idx=0, heading=None, text=body.strip(), char_start=0, char_end=len(body))
        ]
    return chunks


def parse_markdown(text: str, fallback_title: str = "") -> ParsedNote:
    frontmatter, body = _parse_frontmatter(text)
    title = _extract_title(frontmatter, body, fallback_title)
    tags = _extract_tags(frontmatter, body)
    links: list[str] = []
    for lm in WIKILINK_RE.finditer(body):
        target = lm.group(1).strip()
        if target and target not in links:
            links.append(target)
    created_at = frontmatter.get("date") or frontmatter.get("created")
    return ParsedNote(
        title=title,
        frontmatter=frontmatter,
        tags=tags,
        links=links,
        body=body.strip(),
        chunks=split_chunks(body),
        created_at=str(created_at) if created_at is not None else None,
    )
```

- [ ] **步骤 3：编写 `backend/tests/test_markdown_parser.py`**

```python
from app.markdown.parser import parse_markdown, split_chunks


def test_parse_frontmatter_title_tags_links():
    text = (
        "---\n"
        "title: 发布复盘\n"
        "tags: [上线, 复盘]\n"
        "date: 2026-11-28\n"
        "---\n"
        "\n"
        "# 发布复盘\n\n"
        "遗留问题见 [[支付回调]] 和 [[上线检查单|检查单]]。\n"
        "另外 #风险 要跟进。\n"
        "## 改进项\n\n"
        "下次提前冻结文案排期。\n"
    )
    note = parse_markdown(text, fallback_title="note")

    assert note.title == "发布复盘"
    assert note.tags == ["上线", "复盘", "风险"]
    assert note.links == ["支付回调", "上线检查单"]
    assert note.created_at == "2026-11-28"
    assert [c.heading for c in note.chunks] == [None, "改进项"]


def test_title_falls_back_to_filename():
    note = parse_markdown("正文没有标题", fallback_title="我的笔记")
    assert note.title == "我的笔记"


def test_title_from_first_h1():
    note = parse_markdown("# 深度工作\n\n## 小节\n内容")
    assert note.title == "深度工作"
    assert [c.heading for c in note.chunks] == [None, "小节"]


def test_invalid_yaml_is_treated_as_body():
    text = "---\n: bad: yaml: [\n---\n正文"
    note = parse_markdown(text, fallback_title="x")
    assert note.frontmatter == {}
    assert "正文" in note.body


def test_split_chunks_without_headings():
    chunks = split_chunks("只有一段正文，没有小节。")
    assert len(chunks) == 1
    assert chunks[0].heading is None
    assert chunks[0].text == "只有一段正文，没有小节。"
    assert chunks[0].char_start == 0
    assert chunks[0].char_end == len("只有一段正文，没有小节。")
```

- [ ] **步骤 4：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_markdown_parser.py -v
```
预期：5 个测试 PASS。

---

## 任务 3：扫描器与编码容错读取

**文件：**
- 创建：`backend/app/markdown/scanner.py`
- 测试：`backend/tests/test_markdown_scanner.py`

- [ ] **步骤 1：创建 `backend/app/markdown/scanner.py`**

```python
from __future__ import annotations

from pathlib import Path

SKIP_DIRS = {".git", ".obsidian", ".trash"}
MD_SUFFIXES = {".md", ".markdown"}


def iter_markdown_files(root: Path) -> list[Path]:
    """返回 root 下所有 Markdown 文件（绝对路径，按相对路径排序）。

    跳过：隐藏文件/目录、SKIP_DIRS、非 Markdown 后缀。只读，不跟随符号链接。
    """
    root = root.resolve()
    files: list[Path] = []
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part.startswith(".") or part in SKIP_DIRS for part in rel.parts):
            continue
        if path.suffix.lower() not in MD_SUFFIXES:
            continue
        files.append(path)
    files.sort(key=lambda p: p.relative_to(root).as_posix())
    return files


def read_text(path: Path) -> str:
    """读取文本：依次尝试 UTF-8（含 BOM）、GB18030，最后宽松 UTF-8。"""
    data = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")
```

- [ ] **步骤 2：编写 `backend/tests/test_markdown_scanner.py`**

```python
from app.markdown.scanner import iter_markdown_files, read_text


def test_iter_markdown_files_filters(tmp_path):
    (tmp_path / "a.md").write_text("# A", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.markdown").write_text("# B", encoding="utf-8")
    (tmp_path / "sub" / "c.txt").write_text("no", encoding="utf-8")
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian" / "x.md").write_text("no", encoding="utf-8")
    (tmp_path / ".hidden.md").write_text("no", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "README.md").write_text("no", encoding="utf-8")

    rels = [p.relative_to(tmp_path).as_posix() for p in iter_markdown_files(tmp_path)]

    assert rels == ["a.md", "sub/b.markdown"]


def test_read_text_utf8_and_gbk(tmp_path):
    utf8 = tmp_path / "u.md"
    utf8.write_text("中文内容", encoding="utf-8")
    gbk = tmp_path / "g.md"
    gbk.write_bytes("中文内容".encode("gb18030"))

    assert read_text(utf8) == "中文内容"
    assert read_text(gbk) == "中文内容"
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_markdown_scanner.py -v
```
预期：2 个测试 PASS。

---

## 任务 4：仓库层与增量同步

**文件：**
- 创建：`backend/app/repo.py`
- 创建：`backend/app/markdown/sync.py`
- 测试：`backend/tests/test_markdown_sync.py`

- [ ] **步骤 1：创建 `backend/app/repo.py`**

```python
from __future__ import annotations

import json
import sqlite3
from typing import Any


def upsert_source(conn: sqlite3.Connection, path: str, kind: str = "markdown") -> int:
    row = conn.execute("SELECT id FROM sources WHERE path = ?", (path,)).fetchone()
    if row:
        return int(row["id"])
    cur = conn.execute("INSERT INTO sources (path, kind) VALUES (?, ?)", (path, kind))
    conn.commit()
    return int(cur.lastrowid)


def list_sources(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, path, kind, created_at, last_synced_at FROM sources ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]


def _row_to_note(row: sqlite3.Row) -> dict[str, Any]:
    note = dict(row)
    note["frontmatter"] = json.loads(note.pop("frontmatter_json") or "{}")
    note["tags"] = json.loads(note.pop("tags_json") or "[]")
    return note


def list_notes(
    conn: sqlite3.Connection, include_deleted: bool = False
) -> list[dict[str, Any]]:
    sql = (
        "SELECT id, source_id, rel_path, title, note_type, tags_json, body, word_count, "
        "deep_status, created_at, updated_at, deleted_at FROM notes"
    )
    if not include_deleted:
        sql += " WHERE deleted_at IS NULL"
    sql += " ORDER BY updated_at DESC, id DESC"
    return [_row_to_note(r) for r in conn.execute(sql).fetchall()]


def get_note_detail(conn: sqlite3.Connection, note_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    if row is None:
        return None
    note = _row_to_note(row)
    note["links"] = [
        r["target_title"]
        for r in conn.execute(
            "SELECT target_title FROM links WHERE note_id = ? ORDER BY id", (note_id,)
        )
    ]
    note["chunks"] = [
        dict(r)
        for r in conn.execute(
            "SELECT idx, heading, text, char_start, char_end FROM chunks "
            "WHERE note_id = ? ORDER BY idx",
            (note_id,),
        )
    ]
    return note
```

- [ ] **步骤 2：创建 `backend/app/markdown/sync.py`**

```python
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .parser import parse_markdown
from .scanner import iter_markdown_files, read_text


@dataclass
class SyncResult:
    added: int = 0
    updated: int = 0
    removed: int = 0
    unchanged: int = 0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sync_source(conn: sqlite3.Connection, source_id: int, root: Path) -> SyncResult:
    """只读扫描 root，按「rel_path + 内容哈希」增量同步 notes/links/chunks。

    原文件只读；磁盘上已消失的笔记做软删除（deleted_at），不物理删除。
    """
    root = root.resolve()
    result = SyncResult()
    seen: set[str] = set()
    existing = {
        r["rel_path"]: r
        for r in conn.execute(
            "SELECT id, rel_path, file_hash, deleted_at FROM notes WHERE source_id = ?",
            (source_id,),
        ).fetchall()
    }

    for path in iter_markdown_files(root):
        rel = path.relative_to(root).as_posix()
        seen.add(rel)
        data = path.read_bytes()
        file_hash = hashlib.sha256(data).hexdigest()
        mtime = path.stat().st_mtime
        row = existing.get(rel)
        if row is not None and row["file_hash"] == file_hash and row["deleted_at"] is None:
            result.unchanged += 1
            continue

        parsed = parse_markdown(read_text(path), fallback_title=path.stem)
        now = _now()
        fm_json = json.dumps(parsed.frontmatter, ensure_ascii=False, default=str)
        tags_json = json.dumps(parsed.tags, ensure_ascii=False)

        if row is None:
            cur = conn.execute(
                """INSERT INTO notes (source_id, rel_path, file_hash, title, note_type,
                       frontmatter_json, tags_json, body, word_count, file_mtime,
                       created_at, updated_at, deep_status)
                   VALUES (?, ?, ?, ?, 'markdown', ?, ?, ?, ?, ?, ?, ?, 'pending')""",
                (
                    source_id,
                    rel,
                    file_hash,
                    parsed.title,
                    fm_json,
                    tags_json,
                    parsed.body,
                    len(parsed.body),
                    mtime,
                    parsed.created_at,
                    now,
                ),
            )
            note_id = int(cur.lastrowid)
            result.added += 1
        else:
            note_id = int(row["id"])
            conn.execute(
                """UPDATE notes SET file_hash = ?, title = ?, frontmatter_json = ?,
                       tags_json = ?, body = ?, word_count = ?, file_mtime = ?,
                       created_at = ?, updated_at = ?, deleted_at = NULL,
                       deep_status = 'pending'
                   WHERE id = ?""",
                (
                    file_hash,
                    parsed.title,
                    fm_json,
                    tags_json,
                    parsed.body,
                    len(parsed.body),
                    mtime,
                    parsed.created_at,
                    now,
                    note_id,
                ),
            )
            if row["deleted_at"] is not None:
                result.added += 1
            else:
                result.updated += 1

        conn.execute("DELETE FROM links WHERE note_id = ?", (note_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO links (note_id, target_title) VALUES (?, ?)",
            [(note_id, t) for t in parsed.links],
        )
        conn.execute("DELETE FROM chunks WHERE note_id = ?", (note_id,))
        conn.executemany(
            "INSERT INTO chunks (note_id, idx, heading, text, char_start, char_end) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (note_id, c.idx, c.heading, c.text, c.char_start, c.char_end)
                for c in parsed.chunks
            ],
        )

    now = _now()
    for rel, row in existing.items():
        if rel not in seen and row["deleted_at"] is None:
            conn.execute("UPDATE notes SET deleted_at = ? WHERE id = ?", (now, row["id"]))
            result.removed += 1

    conn.execute("UPDATE sources SET last_synced_at = ? WHERE id = ?", (now, source_id))
    conn.commit()
    return result
```

- [ ] **步骤 3：编写 `backend/tests/test_markdown_sync.py`**

```python
from app import db, repo
from app.markdown.sync import sync_source


def _setup(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    db.run_migrations(conn)
    vault = tmp_path / "vault"
    vault.mkdir()
    source_id = repo.upsert_source(conn, str(vault))
    return conn, vault, source_id


def test_sync_adds_notes_links_chunks(tmp_path):
    conn, vault, source_id = _setup(tmp_path)
    (vault / "plan.md").write_text(
        "---\ntags: [上线]\n---\n# 上线计划\n\n见 [[发布复盘]]。\n\n## 风险\n支付回调重试。\n",
        encoding="utf-8",
    )

    result = sync_source(conn, source_id, vault)

    assert (result.added, result.updated, result.removed, result.unchanged) == (1, 0, 0, 0)
    notes = repo.list_notes(conn)
    assert len(notes) == 1
    detail = repo.get_note_detail(conn, notes[0]["id"])
    assert detail["title"] == "上线计划"
    assert detail["tags"] == ["上线"]
    assert detail["links"] == ["发布复盘"]
    assert [c["heading"] for c in detail["chunks"]] == [None, "风险"]


def test_sync_unchanged_and_readonly(tmp_path):
    conn, vault, source_id = _setup(tmp_path)
    note_path = vault / "a.md"
    note_path.write_text("# A\n\n内容", encoding="utf-8")
    before = (note_path.read_bytes(), note_path.stat().st_mtime_ns)

    sync_source(conn, source_id, vault)
    result = sync_source(conn, source_id, vault)

    assert result.unchanged == 1
    assert result.added == result.updated == 0
    after = (note_path.read_bytes(), note_path.stat().st_mtime_ns)
    assert before == after


def test_sync_updates_when_content_changes(tmp_path):
    conn, vault, source_id = _setup(tmp_path)
    note_path = vault / "a.md"
    note_path.write_text("# 旧标题\n\n旧内容", encoding="utf-8")
    sync_source(conn, source_id, vault)
    note_id = repo.list_notes(conn)[0]["id"]

    note_path.write_text("# 新标题\n\n新内容 [[关联]]", encoding="utf-8")
    result = sync_source(conn, source_id, vault)

    assert result.updated == 1
    detail = repo.get_note_detail(conn, note_id)
    assert detail["title"] == "新标题"
    assert detail["links"] == ["关联"]
    assert detail["deep_status"] == "pending"


def test_sync_soft_deletes_and_revives(tmp_path):
    conn, vault, source_id = _setup(tmp_path)
    note_path = vault / "a.md"
    note_path.write_text("# A", encoding="utf-8")
    sync_source(conn, source_id, vault)
    note_id = repo.list_notes(conn)[0]["id"]

    note_path.unlink()
    result = sync_source(conn, source_id, vault)

    assert result.removed == 1
    assert repo.list_notes(conn) == []
    assert repo.list_notes(conn, include_deleted=True)[0]["deleted_at"] is not None

    note_path.write_text("# A 回来了", encoding="utf-8")
    result = sync_source(conn, source_id, vault)

    assert result.added == 1
    detail = repo.get_note_detail(conn, note_id)
    assert detail["deleted_at"] is None
    assert detail["title"] == "A 回来了"
```

- [ ] **步骤 4：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_markdown_sync.py -v
```
预期：4 个测试 PASS。

---

## 任务 5：API 路由与主应用接入

**文件：**
- 创建：`backend/app/api_notes.py`
- 修改：`backend/app/main.py`
- 测试：`backend/tests/test_api_notes.py`

- [ ] **步骤 1：创建 `backend/app/api_notes.py`**

```python
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import db, repo
from .markdown.sync import sync_source

router = APIRouter(prefix="/api")


def _conn(request: Request):
    cfg = request.app.state.settings
    return db.connect(cfg.db_path)


class AddSourceRequest(BaseModel):
    path: str


@router.get("/sources")
def list_sources(request: Request):
    conn = _conn(request)
    try:
        return repo.list_sources(conn)
    finally:
        conn.close()


@router.post("/sources")
def add_source(request: Request, body: AddSourceRequest):
    path = Path(body.path).expanduser().resolve()
    if not path.is_dir():
        raise HTTPException(status_code=400, detail="path must be an existing directory")
    conn = _conn(request)
    try:
        source_id = repo.upsert_source(conn, str(path))
        result = sync_source(conn, source_id, path)
        return {
            "id": source_id,
            "path": str(path),
            "sync": {
                "added": result.added,
                "updated": result.updated,
                "removed": result.removed,
                "unchanged": result.unchanged,
            },
        }
    finally:
        conn.close()


@router.post("/sources/{source_id}/sync")
def sync(request: Request, source_id: int):
    conn = _conn(request)
    try:
        row = conn.execute("SELECT path FROM sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="not found")
        path = Path(row["path"])
        if not path.is_dir():
            raise HTTPException(status_code=400, detail="source directory not found")
        result = sync_source(conn, source_id, path)
        return {
            "added": result.added,
            "updated": result.updated,
            "removed": result.removed,
            "unchanged": result.unchanged,
        }
    finally:
        conn.close()


@router.get("/notes")
def list_notes(request: Request, include_deleted: bool = False):
    conn = _conn(request)
    try:
        return repo.list_notes(conn, include_deleted=include_deleted)
    finally:
        conn.close()


@router.get("/notes/{note_id}")
def get_note(request: Request, note_id: int):
    conn = _conn(request)
    try:
        detail = repo.get_note_detail(conn, note_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="not found")
        return detail
    finally:
        conn.close()
```

- [ ] **步骤 2：修改 `backend/app/main.py`，在 `create_app` 中注册路由**

在 import 区增加：
```python
from .api_notes import router as notes_router
```

在 `create_app` 内、`app = FastAPI(...)` 之后增加：
```python
    app.include_router(notes_router)
```

- [ ] **步骤 3：编写 `backend/tests/test_api_notes.py`**

```python
def test_add_source_and_sync(client, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# A\n\n见 [[B]]", encoding="utf-8")

    r = client.post("/api/sources", json={"path": str(vault)})
    assert r.status_code == 200
    body = r.json()
    assert body["sync"]["added"] == 1

    sources = client.get("/api/sources").json()
    assert len(sources) == 1
    assert sources[0]["path"] == str(vault)

    notes = client.get("/api/notes").json()
    assert len(notes) == 1
    detail = client.get(f"/api/notes/{notes[0]['id']}").json()
    assert detail["title"] == "A"
    assert detail["links"] == ["B"]


def test_add_source_invalid_path(client, tmp_path):
    r = client.post("/api/sources", json={"path": str(tmp_path / "missing")})
    assert r.status_code == 400


def test_sync_endpoint_reports_changes(client, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "a.md").write_text("# A", encoding="utf-8")
    source_id = client.post("/api/sources", json={"path": str(vault)}).json()["id"]

    (vault / "b.md").write_text("# B", encoding="utf-8")
    r = client.post(f"/api/sources/{source_id}/sync")
    assert r.status_code == 200
    assert r.json()["added"] == 1
    assert len(client.get("/api/notes").json()) == 2


def test_get_missing_note_returns_404(client):
    assert client.get("/api/notes/9999").status_code == 404
```

- [ ] **步骤 4：运行全部测试**

运行：
```bash
cd backend && uv run pytest -v
```
预期：计划 01 的 9 个测试 + 本计划 18 个测试（3 + 5 + 2 + 4 + 4）共 27 个全部 PASS。

---

## 完成标准

- `cd backend && uv run pytest -v` 全部 PASS；
- 新增迁移 `002_notes.sql`，以及 `sources / notes / links / chunks` 四张表；
- 解析支持：frontmatter、标题回退、标签（frontmatter + 行内 `#tag`）、`[[双链]]`、按标题切块；
- 扫描跳过隐藏文件、`.git`、`.obsidian`、非 Markdown，兼容 UTF-8 / GB18030；
- 同步按「路径 + 内容哈希」做新增 / 修改 / 软删除 / 复活，原文件只读不改；
- REST 接口：`GET/POST /api/sources`、`POST /api/sources/{id}/sync`、`GET /api/notes`、`GET /api/notes/{id}`；
- 没有执行 `git init`，没有产生任何 commit。
