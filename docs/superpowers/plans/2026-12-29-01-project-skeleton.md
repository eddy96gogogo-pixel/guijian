# 01 · 项目骨架与本地服务 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法跟踪进度。
> **注意：不执行 `git init`，不提交代码。** 本计划已去掉所有 git 步骤。

**目标：** 搭起后端 FastAPI + 前端 React/Vite 的最小骨架，本地服务监听 `127.0.0.1:8787`，带配置、数据目录与 SQLite 迁移能力。

**架构：** 后端用 `uv` 管理 Python 依赖，FastAPI 提供 `/api/health` 与 `/api/status`；`config.py` 负责数据目录与端口配置（环境变量 `SHIYU_DATA_DIR` 可覆盖）；`db.py` 负责 SQLite 连接与 migrations 目录下的 SQL 迁移；前端 Vite 开发代理 `/api` 到 `127.0.0.1:8787`，页面只展示服务状态。

**技术栈：** Python 3.12（`uv python pin 3.12`，避开 ONNX Runtime / llama.cpp 在 3.15 上无预编译 wheel 的问题）+ uv + FastAPI + uvicorn + pytest + httpx；Node 22 + Vite + React + TypeScript。

---

## 文件结构

```
agent_project/
  backend/
    pyproject.toml
    app/
      __init__.py
      config.py        # 配置加载：data_dir / host / port / version
      db.py            # SQLite 连接 + 迁移执行器
      main.py          # FastAPI 应用与路由
    migrations/
      001_init.sql     # 初始表：app_state
    tests/
      conftest.py
      test_config.py
      test_db.py
      test_health.py
  frontend/
    package.json
    vite.config.ts
    tsconfig.json
    index.html
    src/
      main.tsx
      App.tsx
      api.ts
      styles.css
  scripts/
    dev.sh             # 同时启动后端与前端，Ctrl-C 一起退出
```

---

## 任务 1：后端项目与配置

**文件：**
- 创建：`backend/pyproject.toml`
- 创建：`backend/app/__init__.py`
- 创建：`backend/app/config.py`
- 测试：`backend/tests/test_config.py`

- [ ] **步骤 1：创建 `backend/pyproject.toml`**

```toml
[project]
name = "shiyu-backend"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = [
    "fastapi>=0.115",
    "uvicorn>=0.30",
]

[dependency-groups]
dev = [
    "pytest>=8.0",
    "httpx>=0.27",
]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
```

- [ ] **步骤 2：创建 `backend/app/__init__.py` 与 `backend/app/config.py`**

```python
# backend/app/__init__.py
__version__ = "0.1.0"
```

```python
# backend/app/config.py
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import __version__

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    version: str = __version__

    @property
    def db_path(self) -> Path:
        return self.data_dir / "shiyu.db"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    data_dir = Path(
        os.environ.get("SHIYU_DATA_DIR", str(Path.home() / "shiyu"))
    ).expanduser()
    host = os.environ.get("SHIYU_HOST", DEFAULT_HOST)
    port = int(os.environ.get("SHIYU_PORT", DEFAULT_PORT))
    return Settings(data_dir=data_dir, host=host, port=port)
```

- [ ] **步骤 3：编写 `backend/tests/test_config.py`**

```python
from app.config import Settings, load_settings


def test_load_settings_defaults(monkeypatch, tmp_path):
    monkeypatch.setenv("SHIYU_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("SHIYU_HOST", raising=False)
    monkeypatch.delenv("SHIYU_PORT", raising=False)

    s = load_settings()

    assert s.data_dir == tmp_path / "data"
    assert s.host == "127.0.0.1"
    assert s.port == 8787
    assert s.db_path == tmp_path / "data" / "shiyu.db"


def test_load_settings_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("SHIYU_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SHIYU_HOST", "0.0.0.0")
    monkeypatch.setenv("SHIYU_PORT", "9000")

    s = load_settings()

    assert s.host == "0.0.0.0"
    assert s.port == 9000


def test_ensure_dirs_creates_data_and_audio(tmp_path):
    s = Settings(data_dir=tmp_path / "new")
    s.ensure_dirs()
    assert (tmp_path / "new").is_dir()
    assert (tmp_path / "new" / "audio").is_dir()
```

- [ ] **步骤 4：安装依赖并运行测试**

运行：
```bash
cd backend && uv python pin 3.12 && uv sync && uv run pytest tests/test_config.py -v
```
预期：3 个测试 PASS。

---

## 任务 2：SQLite 连接与迁移执行器

**文件：**
- 创建：`backend/app/db.py`
- 创建：`backend/migrations/001_init.sql`
- 测试：`backend/tests/test_db.py`

- [ ] **步骤 1：创建 `backend/migrations/001_init.sql`**

```sql
CREATE TABLE IF NOT EXISTS app_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
```

- [ ] **步骤 2：创建 `backend/app/db.py`**

```python
from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
          name TEXT PRIMARY KEY,
          applied_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )


def applied_migrations(conn: sqlite3.Connection) -> list[str]:
    _ensure_migrations_table(conn)
    rows = conn.execute("SELECT name FROM schema_migrations ORDER BY name").fetchall()
    return [r["name"] for r in rows]


def run_migrations(
    conn: sqlite3.Connection, migrations_dir: Path = MIGRATIONS_DIR
) -> list[str]:
    """按文件名顺序执行未应用的 SQL 迁移，返回本次应用的迁移名。"""
    applied: list[str] = []
    done = set(applied_migrations(conn))
    for path in sorted(migrations_dir.glob("*.sql")):
        if path.name in done:
            continue
        sql = path.read_text(encoding="utf-8")
        with conn:
            conn.executescript(sql)
            conn.execute(
                "INSERT INTO schema_migrations (name) VALUES (?)", (path.name,)
            )
        applied.append(path.name)
    return applied
```

- [ ] **步骤 3：编写 `backend/tests/test_db.py`**

```python
import sqlite3

from app import db


def test_run_migrations_applies_init(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    applied = db.run_migrations(conn)

    assert applied == ["001_init.sql"]
    assert "001_init.sql" in db.applied_migrations(conn)

    conn.execute("INSERT INTO app_state (key, value) VALUES ('k', 'v')")
    row = conn.execute("SELECT value FROM app_state WHERE key = 'k'").fetchone()
    assert row["value"] == "v"


def test_run_migrations_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    db.run_migrations(conn)
    again = db.run_migrations(conn)

    assert again == []


def test_connect_enables_foreign_keys(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
```

- [ ] **步骤 4：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_db.py -v
```
预期：3 个测试 PASS。

---

## 任务 3：FastAPI 应用与接口

**文件：**
- 创建：`backend/app/main.py`
- 测试：`backend/tests/conftest.py`
- 测试：`backend/tests/test_health.py`

- [ ] **步骤 1：创建 `backend/app/main.py`**

```python
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import __version__, db
from .config import Settings, load_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or load_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        cfg.ensure_dirs()
        conn = db.connect(cfg.db_path)
        db.run_migrations(conn)
        conn.close()
        yield

    app = FastAPI(title="Shiyu", version=__version__, lifespan=lifespan)
    app.state.settings = cfg

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    @app.get("/api/status")
    def status() -> dict:
        return {
            "version": __version__,
            "data_dir": str(cfg.data_dir),
            "db_ready": cfg.db_path.exists(),
            "host": cfg.host,
            "port": cfg.port,
        }

    return app


app = create_app()
```

- [ ] **步骤 2：创建 `backend/tests/conftest.py` 与 `backend/tests/test_health.py`**

```python
# backend/tests/conftest.py
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    app = create_app(settings)
    with TestClient(app) as c:
        yield c
```

```python
# backend/tests/test_health.py
def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "0.1.0"}


def test_status_initializes_data_dir_and_db(client, tmp_path):
    r = client.get("/api/status")
    assert r.status_code == 200
    body = r.json()
    assert body["db_ready"] is True
    assert body["port"] == 8787
    assert (tmp_path / "data" / "shiyu.db").exists()
    assert (tmp_path / "data" / "audio").is_dir()


def test_migrations_applied_on_startup(client, tmp_path):
    import sqlite3

    conn = sqlite3.connect(tmp_path / "data" / "shiyu.db")
    rows = conn.execute("SELECT name FROM schema_migrations").fetchall()
    assert ("001_init.sql",) in rows
```

- [ ] **步骤 3：运行全部后端测试**

运行：
```bash
cd backend && uv run pytest -v
```
预期：9 个测试全部 PASS。

- [ ] **步骤 4：手动启动后端验证**

运行：
```bash
cd backend && SHIYU_DATA_DIR=/tmp/shiyu-dev uv run uvicorn app.main:app --host 127.0.0.1 --port 8787
```
另开终端运行 `curl -s http://127.0.0.1:8787/api/health`，预期输出 `{"status":"ok","version":"0.1.0"}`；`curl -s http://127.0.0.1:8787/api/status` 返回含 `data_dir` 的 JSON。验证后 Ctrl-C 停止。

---

## 任务 4：前端 Vite + React 骨架

**文件：**
- 创建：`frontend/package.json`
- 创建：`frontend/vite.config.ts`
- 创建：`frontend/tsconfig.json`
- 创建：`frontend/index.html`
- 创建：`frontend/src/main.tsx`
- 创建：`frontend/src/api.ts`
- 创建：`frontend/src/App.tsx`
- 创建：`frontend/src/styles.css`

- [ ] **步骤 1：创建 `frontend/package.json`、`frontend/vite.config.ts`、`frontend/tsconfig.json`**

```json
{
  "name": "shiyu-frontend",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc --noEmit && vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "react": "^18.3.1",
    "react-dom": "^18.3.1"
  },
  "devDependencies": {
    "@types/react": "^18.3.12",
    "@types/react-dom": "^18.3.1",
    "@vitejs/plugin-react": "^4.3.4",
    "typescript": "^5.7.2",
    "vite": "^6.0.3"
  }
}
```

```ts
// frontend/vite.config.ts
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8787",
    },
  },
});
```

```json
// frontend/tsconfig.json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM"],
    "jsx": "react-jsx",
    "module": "ESNext",
    "moduleResolution": "bundler",
    "strict": true,
    "skipLibCheck": true,
    "noEmit": true
  },
  "include": ["src"]
}
```

- [ ] **步骤 2：创建 `frontend/index.html`、`frontend/src/main.tsx`、`frontend/src/api.ts`**

```html
<!-- frontend/index.html -->
<!doctype html>
<html lang="zh">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>拾语</title>
</head>
<body>
  <div id="root"></div>
  <script type="module" src="/src/main.tsx"></script>
</body>
</html>
```

```tsx
// frontend/src/main.tsx
import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
```

```ts
// frontend/src/api.ts
export interface ServiceStatus {
  version: string;
  data_dir: string;
  db_ready: boolean;
  host: string;
  port: number;
}

export async function fetchStatus(): Promise<ServiceStatus> {
  const res = await fetch("/api/status");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}
```

- [ ] **步骤 3：创建 `frontend/src/App.tsx` 与 `frontend/src/styles.css`**

```tsx
// frontend/src/App.tsx
import { useEffect, useState } from "react";
import { fetchStatus, type ServiceStatus } from "./api";

export default function App() {
  const [status, setStatus] = useState<ServiceStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchStatus().then(setStatus).catch((e) => setError(String(e)));
  }, []);

  return (
    <div className="app">
      <aside className="side">
        <div className="brand">
          <span className="mark"><i /><i /><i /><i /></span>
          <div>
            <div className="brand-name">拾语</div>
            <div className="brand-sub">SHIYU · 工作名</div>
          </div>
        </div>
        <nav className="nav">
          <div className="nav-label">工作台</div>
          <button className="nav-item is-active">工作台</button>
          <button className="nav-item">笔记库</button>
          <button className="nav-item">待办</button>
          <div className="nav-label">智能</div>
          <button className="nav-item">问答</button>
          <button className="nav-item">简报</button>
          <div className="nav-label">系统</div>
          <button className="nav-item">模型与设置</button>
          <button className="nav-item">产品全景</button>
        </nav>
        <div className="side-foot">
          <div className="svc">
            <span className={status ? "svc-dot ok" : "svc-dot"} />
            {status ? "本地服务 · 已连接" : error ? "本地服务 · 未连接" : "本地服务 · 连接中"}
          </div>
          <div className="svc-note">
            {status ? `${status.host}:${status.port} · v${status.version}` : "127.0.0.1:8787"}
          </div>
        </div>
      </aside>
      <main className="workspace">
        <header className="topbar">
          <h1>工作台</h1>
          <span className="mode-pill">本地 · CPU 模型</span>
        </header>
        <section className="content">
          <div className="panel">
            <div className="panel-head"><h2>服务状态</h2></div>
            <div className="panel-body">
              {error && <p className="err">无法连接本地服务：{error}</p>}
              {!status && !error && <p className="muted">正在连接本地服务…</p>}
              {status && (
                <ul className="kv">
                  <li><span>版本</span><span>{status.version}</span></li>
                  <li><span>数据目录</span><span className="mono">{status.data_dir}</span></li>
                  <li><span>数据库</span><span>{status.db_ready ? "已就绪" : "未就绪"}</span></li>
                  <li><span>监听地址</span><span className="mono">{status.host}:{status.port}</span></li>
                </ul>
              )}
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
```

```css
/* frontend/src/styles.css */
:root {
  --bg: #e8e5dd;
  --surface: #faf9f5;
  --surface-2: #f2f0e9;
  --ink: #1c1d19;
  --ink-2: #56584e;
  --ink-3: #8a8c80;
  --line: #dfdcd1;
  --line-2: #c9c5b7;
  --accent: #2c4c73;
  --accent-soft: #e3e9f0;
  --ok: #2b6a4c;
  --red: #9b3c32;
  --font-display: "Songti SC", "STSong", serif;
  --font-body: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  --font-mono: "SFMono-Regular", Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 13.5px/1.62 var(--font-body); }
button { font: inherit; color: inherit; background: none; border: none; cursor: pointer; }
.app { max-width: 1320px; margin: 0 auto; min-height: 100vh; display: grid; grid-template-columns: 204px minmax(0, 1fr); background: var(--surface); border: 1px solid var(--line-2); }
.side { background: var(--surface-2); border-right: 1px solid var(--line); display: flex; flex-direction: column; }
.brand { display: flex; align-items: center; gap: 9px; padding: 16px; border-bottom: 1px solid var(--line); }
.mark { width: 26px; height: 26px; border-radius: 7px; background: var(--ink); display: flex; align-items: center; justify-content: center; gap: 2px; }
.mark i { display: block; width: 2.5px; border-radius: 1px; background: var(--surface); }
.mark i:nth-child(1) { height: 7px; } .mark i:nth-child(2) { height: 13px; }
.mark i:nth-child(3) { height: 9px; } .mark i:nth-child(4) { height: 5px; }
.brand-name { font-family: var(--font-display); font-weight: 700; font-size: 17px; letter-spacing: .06em; }
.brand-sub { font-family: var(--font-mono); font-size: 9.5px; color: var(--ink-3); }
.nav { padding: 14px 8px; display: flex; flex-direction: column; gap: 1px; flex: 1; }
.nav-label { font-family: var(--font-mono); font-size: 10px; letter-spacing: .1em; color: var(--ink-3); padding: 10px 9px 5px; }
.nav-item { text-align: left; padding: 6px 9px; border-radius: 5px; border-left: 2px solid transparent; color: var(--ink-2); }
.nav-item:hover { background: var(--line); color: var(--ink); }
.nav-item.is-active { background: var(--surface); color: var(--ink); border-left-color: var(--accent); font-weight: 500; }
.side-foot { padding: 12px 16px 14px; border-top: 1px solid var(--line); }
.svc { display: flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--ink-2); }
.svc-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--ink-3); }
.svc-dot.ok { background: var(--ok); }
.svc-note { font-family: var(--font-mono); font-size: 9.5px; color: var(--ink-3); margin-top: 4px; }
.workspace { display: flex; flex-direction: column; min-width: 0; }
.topbar { display: flex; align-items: center; justify-content: space-between; padding: 13px 22px; border-bottom: 1px solid var(--line); }
.topbar h1 { margin: 0; font-family: var(--font-display); font-size: 15px; }
.mode-pill { font-family: var(--font-mono); font-size: 10.5px; border: 1px solid var(--line-2); border-radius: 20px; padding: 2px 9px; }
.content { padding: 20px 22px; }
.panel { border: 1px solid var(--line); border-radius: 8px; background: var(--surface); }
.panel-head { padding: 11px 14px; border-bottom: 1px solid var(--line); }
.panel-head h2 { margin: 0; font-family: var(--font-display); font-size: 13.5px; }
.panel-body { padding: 12px 14px; }
.kv { list-style: none; margin: 0; padding: 0; }
.kv li { display: flex; justify-content: space-between; gap: 16px; padding: 6px 0; border-top: 1px solid var(--line); }
.kv li:first-child { border-top: none; }
.kv span:first-child { color: var(--ink-3); }
.mono { font-family: var(--font-mono); font-size: 11.5px; }
.muted { color: var(--ink-3); }
.err { color: var(--red); margin: 0; }
```

- [ ] **步骤 4：安装依赖并验证构建**

运行：
```bash
cd frontend && pnpm install && pnpm build
```
预期：`tsc --noEmit` 无报错，`vite build` 输出 `dist/`，退出码 0。

---

## 任务 5：一键启动脚本与端到端验证

**文件：**
- 创建：`scripts/dev.sh`

- [ ] **步骤 1：创建 `scripts/dev.sh`**

```bash
#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "$ROOT/backend"
uv run uvicorn app.main:app --host 127.0.0.1 --port 8787 &
BACKEND_PID=$!

cd "$ROOT/frontend"
pnpm dev &
FRONTEND_PID=$!

cleanup() {
  kill "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

wait
```

- [ ] **步骤 2：赋予执行权限**

运行：
```bash
chmod +x scripts/dev.sh
```

- [ ] **步骤 3：端到端验证**

运行：
```bash
SHIYU_DATA_DIR=/tmp/shiyu-dev ./scripts/dev.sh
```
预期：
- 终端显示 uvicorn 监听 `127.0.0.1:8787` 与 Vite 监听 `http://localhost:5173`；
- 浏览器打开 `http://localhost:5173`，左侧服务状态显示“本地服务 · 已连接”，右侧显示版本、数据目录、数据库已就绪；
- 断开后端（Ctrl-C 或单独结束 uvicorn）后刷新前端，左侧显示“本地服务 · 未连接”；
- Ctrl-C 后两个进程都退出。

---

## 完成标准

- `cd backend && uv run pytest -v` 全部 PASS（9 个测试）；
- `cd frontend && pnpm build` 无报错；
- `./scripts/dev.sh` 能同时拉起后端和前端，页面显示本地服务状态；
- 数据目录可通过 `SHIYU_DATA_DIR` 配置，默认 `~/shiyu`；
- 没有执行 `git init`，没有产生任何 commit。
