# 07 · 前端页面与首次启动向导 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法跟踪进度。
> **注意：不执行 `git init`，不提交代码。**

**目标：** 把后端 API 接成完整的桌面端 Web 界面：工作台、笔记库（全部 / 主题 / 待整理）、待办、问答、简报、模型与设置、产品全景，以及首次启动向导；语音笔记支持点击转写片段跳转播放并高亮。

**架构：** React 18 + TypeScript + Vite；React Router 管路由；TanStack Query 管请求与缓存；手写 CSS 变量沿用 demo 编辑部风格；`react-markdown + remark-gfm` 渲染正文；音频用 `HTMLAudioElement` + `currentTime` 做时间戳联动；`MediaRecorder` 录音上传。

**技术栈：** `react-router-dom` + `@tanstack/react-query` + `react-markdown` + `remark-gfm` + `vitest`（只测纯函数）。

**前置：** 计划 01 的前端骨架（`frontend/src/main.tsx`、`App.tsx`、`api.ts`、`styles.css`）已存在。

---

## 文件结构

```
frontend/
  package.json               # 修改：补依赖与 test 脚本
  src/
    main.tsx                 # 修改：挂 Router + QueryClient
    App.tsx                  # 修改：布局 + 路由出口
    api.ts                   # 修改：完整 API 客户端
    lib/
      format.ts              # 时间戳 / 时长 / 相对时间格式化
      highlight.ts           # 播放时间 → 当前分段
    components/
      Layout.tsx             # 侧边导航 + 顶栏 + 服务状态
      NoteDetail.tsx         # 笔记详情（正文 / 待办 / 转写 / 音频）
    pages/
      HomePage.tsx           # 工作台
      NotesPage.tsx          # 笔记库（全部 / 主题 / 待整理）
      TodosPage.tsx          # 待办
      AskPage.tsx            # 问答
      BriefPage.tsx          # 简报
      SettingsPage.tsx       # 模型与设置
      AboutPage.tsx          # 产品全景
      OnboardingPage.tsx     # 首次启动向导
    styles.css               # 修改：补充页面样式
  src/lib/__tests__/
    format.test.ts
    highlight.test.ts
```

---

## 任务 1：依赖、路由与布局

**文件：**
- 修改：`frontend/package.json`
- 创建：`frontend/src/components/Layout.tsx`
- 修改：`frontend/src/main.tsx`
- 修改：`frontend/src/App.tsx`
- 修改：`frontend/src/styles.css`

- [ ] **步骤 1：修改 `frontend/package.json`**

```json
{
  "name": "shiyu-frontend",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc --noEmit && vite build",
    "preview": "vite preview",
    "test": "vitest run"
  },
  "dependencies": {
    "@tanstack/react-query": "^5.62.0",
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "react-markdown": "^9.0.1",
    "react-router-dom": "^6.28.0",
    "remark-gfm": "^4.0.0"
  },
  "devDependencies": {
    "@types/react": "^18.3.12",
    "@types/react-dom": "^18.3.1",
    "@vitejs/plugin-react": "^4.3.4",
    "typescript": "^5.7.2",
    "vite": "^6.0.3",
    "vitest": "^2.1.8"
  }
}
```

- [ ] **步骤 2：创建 `frontend/src/components/Layout.tsx`**

```tsx
import { NavLink, Outlet } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { fetchStatus } from "../api";

const NAV = [
  { group: "工作台", items: [
    { to: "/", label: "工作台", end: true },
    { to: "/notes", label: "笔记库" },
    { to: "/todos", label: "待办" },
  ]},
  { group: "智能", items: [
    { to: "/ask", label: "问答" },
    { to: "/brief", label: "简报" },
  ]},
  { group: "系统", items: [
    { to: "/settings", label: "模型与设置" },
    { to: "/about", label: "产品全景" },
  ]},
];

export default function Layout() {
  const { data: status, error } = useQuery({ queryKey: ["status"], queryFn: fetchStatus });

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
          {NAV.map((g) => (
            <div key={g.group} className="nav-group">
              <div className="nav-label">{g.group}</div>
              {g.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) => "nav-item" + (isActive ? " is-active" : "")}
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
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
        <Outlet />
      </main>
    </div>
  );
}
```

- [ ] **步骤 3：改写 `frontend/src/main.tsx`**

```tsx
import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import "./styles.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, staleTime: 10_000 } },
});

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>
);
```

- [ ] **步骤 4：改写 `frontend/src/App.tsx`**

```tsx
import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import HomePage from "./pages/HomePage";
import NotesPage from "./pages/NotesPage";
import TodosPage from "./pages/TodosPage";
import AskPage from "./pages/AskPage";
import BriefPage from "./pages/BriefPage";
import SettingsPage from "./pages/SettingsPage";
import AboutPage from "./pages/AboutPage";
import OnboardingPage from "./pages/OnboardingPage";

export default function App() {
  return (
    <Routes>
      <Route path="/onboarding" element={<OnboardingPage />} />
      <Route element={<Layout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/notes" element={<NotesPage />} />
        <Route path="/notes/:noteId" element={<NotesPage />} />
        <Route path="/todos" element={<TodosPage />} />
        <Route path="/ask" element={<AskPage />} />
        <Route path="/brief" element={<BriefPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/about" element={<AboutPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
```

- [ ] **步骤 5：补充 `frontend/src/styles.css` 的布局与通用样式**

在现有样式末尾追加：

```css
.nav-group { display: flex; flex-direction: column; gap: 1px; }
.topbar h1 { margin: 0; }
.topbar-right { display: flex; align-items: center; gap: 10px; }
.page { display: flex; flex-direction: column; gap: 16px; }
.page-title { font-family: var(--font-display); font-size: 21px; font-weight: 600; margin: 0; }
.page-sub { font-size: 12.5px; color: var(--ink-2); margin: 0; }
.grid-2 { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); gap: 14px; align-items: start; }
.row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.btn-primary { background: var(--ink); border: 1px solid var(--ink); color: var(--surface); }
.btn { font-size: 12.5px; padding: 5px 11px; border-radius: 5px; border: 1px solid var(--line-2); background: var(--surface); }
.btn:hover { border-color: var(--accent); }
.tag { font-family: var(--font-mono); font-size: 10.5px; border: 1px solid var(--line); border-radius: 3px; padding: 1px 6px; background: var(--surface-2); color: var(--ink-2); }
.pill { font-family: var(--font-mono); font-size: 10px; padding: 1px 7px; border-radius: 999px; border: 1px solid var(--line-2); }
.pill.ok { background: #dfece3; color: var(--ok); border-color: transparent; }
.pill.warn { background: #f2e8d5; color: #9a641d; border-color: transparent; }
.pill.err { background: #f3e4e0; color: var(--red); border-color: transparent; }
.muted { color: var(--ink-3); }
.mono { font-family: var(--font-mono); font-size: 11.5px; }
.list { list-style: none; margin: 0; padding: 0; }
.list > li { padding: 9px 14px; border-top: 1px solid var(--line); }
.list > li:first-child { border-top: none; }

/* 笔记库 */
.notes-layout { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 14px; align-items: start; }
.index-rows { max-height: 640px; overflow-y: auto; }
.index-row { display: block; width: 100%; text-align: left; padding: 9px 12px; border-top: 1px solid var(--line); border-left: 2px solid transparent; background: none; }
.index-row.is-active { background: var(--accent-soft); border-left-color: var(--accent); }
.index-title { display: block; font-family: var(--font-display); font-size: 13.5px; font-weight: 600; }
.index-sum { display: block; font-size: 11.5px; color: var(--ink-2); }
.tabs { display: flex; gap: 6px; padding: 9px 12px; border-bottom: 1px solid var(--line); }
.tab { font-size: 11.5px; padding: 2px 9px; border-radius: 4px; border: 1px solid transparent; background: none; }
.tab.is-active { background: var(--ink); color: var(--surface); }

/* 详情 */
.reader { padding: 18px 22px; }
.detail-title { font-family: var(--font-display); font-size: 24px; font-weight: 700; margin: 6px 0; }
.detail-block { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); }
.detail-block h3 { font-family: var(--font-mono); font-size: 10.5px; letter-spacing: .08em; color: var(--ink-3); margin: 0 0 7px; }
.audio-bar { display: flex; align-items: center; gap: 10px; background: var(--surface-2); border: 1px solid var(--line); border-radius: 7px; padding: 7px 11px; margin-top: 12px; }
.seg { display: flex; gap: 10px; padding: 6px 8px; border-radius: 5px; cursor: pointer; }
.seg:hover { background: var(--surface-2); }
.seg.is-active { background: var(--accent-soft); }
.seg time { font-family: var(--font-mono); font-size: 10px; color: var(--accent); }
.seg p { margin: 0; font-size: 12.5px; color: var(--ink-2); }

/* 问答 */
.ask-shell { display: flex; flex-direction: column; gap: 14px; max-width: 820px; }
.ask-thread { display: flex; flex-direction: column; gap: 12px; }
.bubble-user { align-self: flex-end; background: var(--ink); color: var(--surface); padding: 8px 13px; border-radius: 10px 10px 3px 10px; }
.agent-answer { border: 1px solid var(--line); border-radius: 7px; padding: 12px 14px; background: var(--surface); }
.ask-form { display: flex; gap: 7px; }
.ask-form input { flex: 1; border: 1px solid var(--line-2); border-radius: 6px; padding: 8px 11px; background: var(--surface); }
.cite { font-family: var(--font-mono); font-size: 10px; color: var(--accent); background: var(--accent-soft); padding: 0 4px; border-radius: 3px; margin-left: 3px; }

/* 设置 */
.kv { list-style: none; margin: 0; padding: 0; }
.kv li { display: flex; justify-content: space-between; gap: 12px; padding: 6px 0; border-top: 1px solid var(--line); }
.kv li:first-child { border-top: none; }
.kv .k { color: var(--ink-3); }

@media (max-width: 980px) {
  .app { grid-template-columns: minmax(0, 1fr); }
  .notes-layout, .grid-2 { grid-template-columns: minmax(0, 1fr); }
}
```

- [ ] **步骤 6：确认构建**

运行：
```bash
cd frontend && pnpm install && pnpm build
```
预期：此时页面组件尚未创建会报错——放到任务 7 再跑构建。本任务只做依赖安装：
```bash
cd frontend && pnpm install
```

---

## 任务 2：API 客户端

**文件：**
- 修改：`frontend/src/api.ts`
- 创建：`frontend/src/lib/format.ts`
- 创建：`frontend/src/lib/highlight.ts`
- 测试：`frontend/src/lib/__tests__/format.test.ts`
- 测试：`frontend/src/lib/__tests__/highlight.test.ts`

- [ ] **步骤 1：改写 `frontend/src/api.ts`**

```ts
async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`HTTP ${res.status}: ${text.slice(0, 200)}`);
  }
  return res.json() as Promise<T>;
}

const post = <T>(url: string, body?: unknown) =>
  request<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export interface ServiceStatus {
  version: string;
  data_dir: string;
  db_ready: boolean;
  host: string;
  port: number;
}

export interface Source { id: number; path: string; kind: string; last_synced_at: string | null; }
export interface NoteSummary {
  id: number; source_id: number; rel_path: string; title: string; note_type: string;
  tags: string[]; body: string; word_count: number; deep_status: string;
  created_at: string | null; updated_at: string; deleted_at: string | null;
}
export interface NoteChunk { idx: number; heading: string | null; text: string; char_start: number; char_end: number; }
export interface NoteDetail extends NoteSummary {
  frontmatter: Record<string, unknown>;
  links: string[];
  chunks: NoteChunk[];
}
export interface TranscriptSegment { idx: number; start_s: number; end_s: number; text: string; }
export interface TranscriptResponse { note_id: number; segments: TranscriptSegment[]; has_audio: boolean; }
export interface Topic { id: number; name: string; summary: string; note_ids: number[]; }
export interface Todo { id: number; note_id: number; text: string; due: string | null; done: number; note_title?: string; }
export interface Job { id: number; kind: string; status: string; progress: number; total: number; error: string | null; }
export interface SearchHit { note_id: number; chunk_id: number; score: number; snippet: string; heading: string | null; }
export interface AskResponse { answer: string; citations: { note_id: number; time?: string | null }[]; tool_trace: unknown[]; }
export interface Brief { id: number; kind: string; content: string; created_at: string; }
export interface Approval { id: number; action: string; payload: Record<string, unknown>; status: string; }

export const fetchStatus = () => request<ServiceStatus>("/api/status");

export const fetchSources = () => request<Source[]>("/api/sources");
export const addSource = (path: string) => post<{ id: number; sync: Record<string, number> }>("/api/sources", { path });
export const syncSource = (id: number) => post<Record<string, number>>(`/api/sources/${id}/sync`);

export const fetchNotes = () => request<NoteSummary[]>("/api/notes");
export const fetchNote = (id: number) => request<NoteDetail>(`/api/notes/${id}`);
export const fetchTranscript = (id: number) => request<TranscriptResponse>(`/api/notes/${id}/transcript`);
export const audioUrl = (id: number) => `/api/notes/${id}/audio`;

export const fastOrganize = (sourceId?: number) =>
  post<{ notes_indexed: number; chunks_indexed: number; chunks_embedded: number; links_resolved: number }>(
    "/api/organize/fast", sourceId ? { source_id: sourceId } : {}
  );
export const deepOrganize = () => post<{ job_id: number; note_count: number }>("/api/organize/deep", {});
export const searchNotes = (query: string, limit = 10) => post<SearchHit[]>("/api/search", { query, limit });

export const fetchJobs = () => request<Job[]>("/api/jobs");
export const fetchTodos = () => request<Todo[]>("/api/todos");
export const fetchTopics = () => request<Topic[]>("/api/topics");
export const rebuildTopics = () => post<{ topics: Topic[] }>("/api/topics/rebuild");

export const askQuestion = (question: string) => post<AskResponse>("/api/ask", { question });
export const captureText = (text: string) =>
  post<{ note_id: number; structured: Record<string, unknown>; related: unknown[] }>("/api/capture", { text });

export const generateDailyBrief = () => post<{ brief: string }>("/api/briefs/daily");
export const generateWeeklyBrief = () => post<{ draft: string }>("/api/briefs/weekly");
export const fetchBrief = (kind: string) => request<Brief>(`/api/briefs/${kind}`);

export const fetchApprovals = (status?: string) =>
  request<Approval[]>(status ? `/api/approvals?status=${status}` : "/api/approvals");
export const decideApproval = (id: number, approve: boolean) =>
  post<{ id: number; status: string }>(`/api/approvals/${id}/decide`, { approve });

export const fetchHotWords = () => request<string[]>("/api/hot-words");
export const addHotWord = (word: string) => post<{ added: boolean; words: string[] }>("/api/hot-words", { word });
export const removeHotWord = (word: string) =>
  request<{ removed: boolean; words: string[] }>(`/api/hot-words/${encodeURIComponent(word)}`, { method: "DELETE" });

export const uploadVoice = (file: File, transcode = true) => {
  const form = new FormData();
  form.append("file", file);
  form.append("transcode", String(transcode));
  return request<{ note_id: number; audio_id: number; duration_s: number; segment_count: number }>(
    "/api/voice/upload", { method: "POST", body: form }
  );
};
```

- [ ] **步骤 2：创建 `frontend/src/lib/format.ts`**

```ts
export function formatClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const m = Math.floor(s / 60);
  const rest = s % 60;
  return `${m}:${String(rest).padStart(2, "0")}`;
}

export function formatDate(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
```

- [ ] **步骤 3：创建 `frontend/src/lib/highlight.ts`**

```ts
import type { TranscriptSegment } from "../api";

export function activeSegmentIndex(segments: TranscriptSegment[], currentTime: number): number {
  for (let i = 0; i < segments.length; i++) {
    const seg = segments[i];
    if (currentTime >= seg.start_s && currentTime < Math.max(seg.end_s, seg.start_s + 0.01)) {
      return i;
    }
  }
  return -1;
}
```

- [ ] **步骤 4：编写测试**

```ts
// frontend/src/lib/__tests__/format.test.ts
import { describe, expect, it } from "vitest";
import { formatClock } from "../format";

describe("formatClock", () => {
  it("formats seconds as m:ss", () => {
    expect(formatClock(0)).toBe("0:00");
    expect(formatClock(7)).toBe("0:07");
    expect(formatClock(65)).toBe("1:05");
  });
});
```

```ts
// frontend/src/lib/__tests__/highlight.test.ts
import { describe, expect, it } from "vitest";
import { activeSegmentIndex } from "../highlight";

const segments = [
  { idx: 0, start_s: 0, end_s: 4, text: "一" },
  { idx: 1, start_s: 4, end_s: 12.5, text: "二" },
];

describe("activeSegmentIndex", () => {
  it("finds the segment for a playback time", () => {
    expect(activeSegmentIndex(segments, 1.2)).toBe(0);
    expect(activeSegmentIndex(segments, 4)).toBe(1);
    expect(activeSegmentIndex(segments, 99)).toBe(-1);
  });
});
```

- [ ] **步骤 5：运行前端测试**

运行：
```bash
cd frontend && pnpm test
```
预期：2 个测试文件全部 PASS。

---

## 任务 3：工作台页面

**文件：**
- 创建：`frontend/src/pages/HomePage.tsx`

- [ ] **步骤 1：创建 `frontend/src/pages/HomePage.tsx`**

```tsx
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  captureText, deepOrganize, fastOrganize, fetchJobs, fetchNotes, fetchTodos, uploadVoice,
} from "../api";

export default function HomePage() {
  const qc = useQueryClient();
  const notes = useQuery({ queryKey: ["notes"], queryFn: fetchNotes });
  const todos = useQuery({ queryKey: ["todos"], queryFn: fetchTodos });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: fetchJobs });

  const fast = useMutation({
    mutationFn: () => fastOrganize(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  const deep = useMutation({ mutationFn: deepOrganize, onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs"] }) });

  const noteCount = notes.data?.length ?? 0;
  const openTodos = (todos.data ?? []).filter((t) => !t.done);
  const lastJob = (jobs.data ?? []).find((j) => j.kind === "deep_organize");

  return (
    <div className="page">
      <header className="topbar">
        <h1>工作台</h1>
        <div className="topbar-right">
          <span className="mode-pill">本地 · CPU 模型</span>
        </div>
      </header>
      <section className="content page">
        <div className="panel">
          <div className="panel-head"><h2>存量整理</h2></div>
          <div className="panel-body">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <span>已接入笔记 <strong>{noteCount}</strong> 条</span>
              <div className="row">
                <button className="btn btn-primary" onClick={() => fast.mutate()}>快速整理</button>
                <button className="btn" onClick={() => deep.mutate()}>深度整理</button>
              </div>
            </div>
            {fast.data && (
              <p className="muted">已索引 {fast.data.notes_indexed} 条笔记、{fast.data.chunks_indexed} 个片段，解析 {fast.data.links_resolved} 条双链。</p>
            )}
            {lastJob && (
              <p className="muted">深度整理任务 #{lastJob.id}：{lastJob.status}（{lastJob.progress}/{lastJob.total}）</p>
            )}
          </div>
        </div>

        <div className="grid-2">
          <div className="panel">
            <div className="panel-head">
              <h2>最近笔记</h2>
              <Link className="link" to="/notes">全部 →</Link>
            </div>
            <ul className="list">
              {(notes.data ?? []).slice(0, 6).map((n) => (
                <li key={n.id}>
                  <Link to={`/notes/${n.id}`}>
                    <span className="index-title">{n.title}</span>
                    <span className="index-sum">{n.body.slice(0, 60)}</span>
                  </Link>
                </li>
              ))}
              {noteCount === 0 && <li className="muted">还没有笔记，去「模型与设置」接入 Markdown 文件夹。</li>}
            </ul>
          </div>
          <div className="panel">
            <div className="panel-head"><h2>今日待办</h2></div>
            <ul className="list">
              {openTodos.slice(0, 5).map((t) => (
                <li key={t.id}>
                  <span>{t.text}</span>
                  {t.due && <span className="pill warn" style={{ marginLeft: 8 }}>{t.due}</span>}
                </li>
              ))}
              {openTodos.length === 0 && <li className="muted">暂无待办。</li>}
            </ul>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>快速记录</h2></div>
          <div className="panel-body row">
            <input
              id="quick-note"
              className="mini-search"
              placeholder="记一句，回车整理入库"
              style={{ flex: 1, minWidth: 240 }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  const input = e.currentTarget;
                  const text = input.value.trim();
                  if (text) {
                    captureText(text).then(() => {
                      input.value = "";
                      qc.invalidateQueries({ queryKey: ["notes"] });
                    });
                  }
                }
              }}
            />
            <label className="btn">
              上传音频
              <input
                type="file"
                accept="audio/*"
                hidden
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) uploadVoice(f).then(() => qc.invalidateQueries({ queryKey: ["notes"] }));
                }}
              />
            </label>
          </div>
        </div>
      </section>
    </div>
  );
}
```

---

## 任务 4：笔记库与详情（含时间戳回放）

**文件：**
- 创建：`frontend/src/components/NoteDetail.tsx`
- 创建：`frontend/src/pages/NotesPage.tsx`

- [ ] **步骤 1：创建 `frontend/src/components/NoteDetail.tsx`**

```tsx
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { audioUrl, fetchNote, fetchTranscript, type TranscriptSegment } from "../api";
import { activeSegmentIndex } from "../lib/highlight";
import { formatClock, formatDate } from "../lib/format";

export default function NoteDetail({ noteId }: { noteId: number }) {
  const note = useQuery({ queryKey: ["note", noteId], queryFn: () => fetchNote(noteId) });
  const transcript = useQuery({
    queryKey: ["transcript", noteId],
    queryFn: () => fetchTranscript(noteId),
    enabled: note.data?.note_type === "voice",
    retry: false,
  });
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [currentTime, setCurrentTime] = useState(0);

  useEffect(() => setCurrentTime(0), [noteId]);

  if (note.isLoading) return <div className="reader muted">加载中…</div>;
  if (note.error || !note.data) return <div className="reader muted">笔记不存在</div>;
  const n = note.data;
  const segments: TranscriptSegment[] = transcript.data?.segments ?? [];
  const activeIdx = activeSegmentIndex(segments, currentTime);
  const duration = segments.length ? segments[segments.length - 1].end_s : 0;

  const jumpTo = (seconds: number) => {
    if (audioRef.current) {
      audioRef.current.currentTime = seconds;
      audioRef.current.play().catch(() => undefined);
    }
  };

  return (
    <article className="reader panel">
      <div className="row">
        <span className="tag">{n.note_type}</span>
        <span className="muted mono">{formatDate(n.updated_at)}</span>
      </div>
      <h2 className="detail-title">{n.title}</h2>
      <p className="muted mono">{n.rel_path}</p>

      {n.note_type === "voice" && transcript.data?.has_audio && (
        <div className="audio-bar">
          <audio
            ref={audioRef}
            src={audioUrl(noteId)}
            controls
            onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
          />
          <span className="mono muted">{formatClock(currentTime)} / {formatClock(duration)}</span>
        </div>
      )}

      <div className="detail-block">
        <h3>正文</h3>
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{n.body || "（空）"}</ReactMarkdown>
      </div>

      {n.links.length > 0 && (
        <div className="detail-block">
          <h3>双链</h3>
          <div className="row">{n.links.map((l) => <span key={l} className="tag">{l}</span>)}</div>
        </div>
      )}

      {segments.length > 0 && (
        <div className="detail-block">
          <h3>原始转写（点击片段跳转播放）</h3>
          {segments.map((seg, i) => (
            <div
              key={seg.idx}
              className={"seg" + (i === activeIdx ? " is-active" : "")}
              onClick={() => jumpTo(seg.start_s)}
            >
              <time>{formatClock(seg.start_s)}</time>
              <p>{seg.text}</p>
            </div>
          ))}
        </div>
      )}

      {n.tags.length > 0 && (
        <div className="detail-block">
          <h3>标签</h3>
          <div className="row">{n.tags.map((t) => <span key={t} className="tag">{t}</span>)}</div>
        </div>
      )}
    </article>
  );
}
```

- [ ] **步骤 2：创建 `frontend/src/pages/NotesPage.tsx`**

```tsx
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { fetchNotes, fetchTopics } from "../api";
import NoteDetail from "../components/NoteDetail";

type Tab = "all" | "topics" | "pending";

export default function NotesPage() {
  const params = useParams();
  const navigate = useNavigate();
  const [tab, setTab] = useState<Tab>("all");
  const [keyword, setKeyword] = useState("");
  const notes = useQuery({ queryKey: ["notes"], queryFn: fetchNotes });
  const topics = useQuery({ queryKey: ["topics"], queryFn: fetchTopics });

  const selectedId = params.noteId ? Number(params.noteId) : null;
  const filtered = useMemo(() => {
    const list = notes.data ?? [];
    if (tab === "pending") return list.filter((n) => n.deep_status === "pending");
    const kw = keyword.trim().toLowerCase();
    if (!kw) return list;
    return list.filter((n) => n.title.toLowerCase().includes(kw) || n.body.toLowerCase().includes(kw));
  }, [notes.data, tab, keyword]);

  return (
    <div className="page">
      <header className="topbar">
        <h1>笔记库</h1>
        <div className="topbar-right"><span className="mode-pill">只读接入 · 原文件不改</span></div>
      </header>
      <section className="content">
        <div className="notes-layout">
          <aside className="panel">
            <div className="tabs">
              {([
                ["all", "全部"],
                ["topics", "主题"],
                ["pending", "待整理"],
              ] as [Tab, string][]).map(([key, label]) => (
                <button key={key} className={"tab" + (tab === key ? " is-active" : "")} onClick={() => setTab(key)}>
                  {label}
                </button>
              ))}
            </div>
            {tab === "topics" ? (
              <ul className="list">
                {(topics.data ?? []).map((t) => (
                  <li key={t.id}>
                    <strong>{t.name}</strong>
                    <div className="muted">{t.summary}</div>
                    <div className="row" style={{ marginTop: 4 }}>
                      {t.note_ids.map((id) => (
                        <Link key={id} className="tag" to={`/notes/${id}`}>#{id}</Link>
                      ))}
                    </div>
                  </li>
                ))}
                {(topics.data ?? []).length === 0 && <li className="muted">还没有主题，去「模型与设置」或简报页触发主题重建。</li>}
              </ul>
            ) : (
              <>
                <div style={{ padding: 9 }}>
                  <input
                    className="mini-search"
                    placeholder="搜索标题或正文"
                    value={keyword}
                    onChange={(e) => setKeyword(e.target.value)}
                  />
                </div>
                <div className="index-rows">
                  {filtered.map((n) => (
                    <button
                      key={n.id}
                      className={"index-row" + (n.id === selectedId ? " is-active" : "")}
                      onClick={() => navigate(`/notes/${n.id}`)}
                    >
                      <span className="index-title">{n.title}</span>
                      <span className="index-sum">{n.body.slice(0, 80)}</span>
                    </button>
                  ))}
                  {filtered.length === 0 && <div className="muted" style={{ padding: 12 }}>没有匹配的笔记。</div>}
                </div>
              </>
            )}
          </aside>
          <div>
            {selectedId ? <NoteDetail noteId={selectedId} /> : <div className="reader panel muted">从左侧选一条笔记查看详情。</div>}
          </div>
        </div>
      </section>
    </div>
  );
}
```

---

## 任务 5：待办 / 问答 / 简报页面

**文件：**
- 创建：`frontend/src/pages/TodosPage.tsx`
- 创建：`frontend/src/pages/AskPage.tsx`
- 创建：`frontend/src/pages/BriefPage.tsx`

- [ ] **步骤 1：创建 `frontend/src/pages/TodosPage.tsx`**

```tsx
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { fetchTodos } from "../api";

export default function TodosPage() {
  const todos = useQuery({ queryKey: ["todos"], queryFn: fetchTodos });
  const list = todos.data ?? [];
  const overdue = list.filter((t) => !t.done && t.due && t.due.includes("逾期"));
  const rest = list.filter((t) => !overdue.includes(t));

  return (
    <div className="page">
      <header className="topbar"><h1>待办</h1></header>
      <section className="content grid-2">
        <div className="panel">
          <div className="panel-head"><h2>待处理</h2></div>
          <ul className="list">
            {rest.map((t) => (
              <li key={t.id}>
                <div>{t.text}</div>
                <div className="row">
                  {t.due && <span className="pill warn">{t.due}</span>}
                  <Link className="tag" to={`/notes/${t.note_id}`}>来自笔记 #{t.note_id}</Link>
                </div>
              </li>
            ))}
            {rest.length === 0 && <li className="muted">暂无待办。</li>}
          </ul>
        </div>
        <div className="panel">
          <div className="panel-head"><h2>已逾期</h2></div>
          <ul className="list">
            {overdue.map((t) => (
              <li key={t.id}>{t.text} <span className="pill err">{t.due}</span></li>
            ))}
            {overdue.length === 0 && <li className="muted">没有逾期项。</li>}
          </ul>
        </div>
      </section>
    </div>
  );
}
```

- [ ] **步骤 2：创建 `frontend/src/pages/AskPage.tsx`**

```tsx
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { askQuestion, type AskResponse } from "../api";

interface Turn {
  question: string;
  response?: AskResponse;
  error?: string;
}

export default function AskPage() {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);

  const ask = useMutation({
    mutationFn: askQuestion,
    onMutate: (q) => {
      setTurns((prev) => [...prev, { question: q }]);
    },
    onSuccess: (response, q) => {
      setTurns((prev) => prev.map((t) => (t.question === q ? { ...t, response } : t)));
    },
    onError: (err, q) => {
      setTurns((prev) => prev.map((t) => (t.question === q ? { ...t, error: String(err) } : t)));
    },
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q || ask.isPending) return;
    setQuestion("");
    ask.mutate(q);
  };

  return (
    <div className="page">
      <header className="topbar"><h1>问答</h1></header>
      <section className="content">
        <div className="ask-shell">
          {turns.length === 0 && <p className="page-sub">问点关于你笔记的事，例如：我上周说过关于发布计划的想法？</p>}
          <div className="ask-thread">
            {turns.map((turn, i) => (
              <div key={i} className="ask-thread">
                <div className="bubble-user">{turn.question}</div>
                {turn.error && <div className="agent-answer muted">查询失败：{turn.error}</div>}
                {turn.response && (
                  <div className="agent-answer">
                    <p style={{ margin: 0 }}>{turn.response.answer}</p>
                    {turn.response.citations.length > 0 && (
                      <div className="row" style={{ marginTop: 8 }}>
                        {turn.response.citations.map((c, idx) => (
                          <Link key={idx} className="tag" to={`/notes/${c.note_id}`}>
                            ▸ 引用 #{c.note_id}{c.time ? ` · ${c.time}` : ""}
                          </Link>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
          <form className="ask-form" onSubmit={submit}>
            <input
              placeholder="问点关于你笔记的事…"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
            />
            <button className="btn btn-primary" type="submit" disabled={ask.isPending}>提问</button>
          </form>
        </div>
      </section>
    </div>
  );
}
```

- [ ] **步骤 3：创建 `frontend/src/pages/BriefPage.tsx`**

```tsx
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchApprovals, fetchBrief, generateDailyBrief, generateWeeklyBrief, rebuildTopics } from "../api";

export default function BriefPage() {
  const qc = useQueryClient();
  const daily = useQuery({ queryKey: ["brief", "daily"], queryFn: () => fetchBrief("daily"), retry: false });
  const weekly = useQuery({ queryKey: ["brief", "weekly"], queryFn: () => fetchBrief("weekly"), retry: false });
  const approvals = useQuery({ queryKey: ["approvals"], queryFn: () => fetchApprovals("pending") });

  const runDaily = useMutation({ mutationFn: generateDailyBrief, onSuccess: () => qc.invalidateQueries({ queryKey: ["brief"] }) });
  const runWeekly = useMutation({ mutationFn: generateWeeklyBrief, onSuccess: () => qc.invalidateQueries({ queryKey: ["brief"] }) });
  const runTopics = useMutation({ mutationFn: rebuildTopics, onSuccess: () => qc.invalidateQueries({ queryKey: ["topics"] }) });

  return (
    <div className="page">
      <header className="topbar"><h1>简报</h1></header>
      <section className="content page">
        <div className="panel">
          <div className="panel-head">
            <h2>每日简报</h2>
            <button className="btn" onClick={() => runDaily.mutate()}>生成</button>
          </div>
          <div className="panel-body">
            {daily.data ? <p style={{ margin: 0 }}>{daily.data.content}</p> : <p className="muted" style={{ margin: 0 }}>尚未生成。</p>}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head">
            <h2>每周复盘草稿</h2>
            <button className="btn" onClick={() => runWeekly.mutate()}>生成</button>
          </div>
          <div className="panel-body">
            {weekly.data ? <pre style={{ whiteSpace: "pre-wrap", margin: 0 }}>{weekly.data.content}</pre> : <p className="muted" style={{ margin: 0 }}>尚未生成。</p>}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head">
            <h2>主题重建与待审批</h2>
            <button className="btn" onClick={() => runTopics.mutate()}>重建主题</button>
          </div>
          <div className="panel-body">
            <p className="muted" style={{ marginTop: 0 }}>待审批写操作：{(approvals.data ?? []).length} 项</p>
          </div>
        </div>
      </section>
    </div>
  );
}
```

---

## 任务 6：模型与设置、产品全景、首次启动向导

**文件：**
- 创建：`frontend/src/pages/SettingsPage.tsx`
- 创建：`frontend/src/pages/AboutPage.tsx`
- 创建：`frontend/src/pages/OnboardingPage.tsx`

- [ ] **步骤 1：创建 `frontend/src/pages/SettingsPage.tsx`**

```tsx
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addHotWord, addSource, fetchHotWords, fetchSources, removeHotWord, syncSource, uploadVoice,
} from "../api";

export default function SettingsPage() {
  const qc = useQueryClient();
  const sources = useQuery({ queryKey: ["sources"], queryFn: fetchSources });
  const hotWords = useQuery({ queryKey: ["hot-words"], queryFn: fetchHotWords });
  const [path, setPath] = useState("");
  const [word, setWord] = useState("");

  const add = useMutation({
    mutationFn: (p: string) => addSource(p),
    onSuccess: () => {
      setPath("");
      qc.invalidateQueries({ queryKey: ["sources"] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
  });
  const sync = useMutation({
    mutationFn: (id: number) => syncSource(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notes"] }),
  });
  const addWord = useMutation({
    mutationFn: (w: string) => addHotWord(w),
    onSuccess: () => {
      setWord("");
      qc.invalidateQueries({ queryKey: ["hot-words"] });
    },
  });
  const delWord = useMutation({
    mutationFn: (w: string) => removeHotWord(w),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["hot-words"] }),
  });

  return (
    <div className="page">
      <header className="topbar"><h1>模型与设置</h1></header>
      <section className="content page">
        <div className="panel">
          <div className="panel-head"><h2>Markdown 接入（只读）</h2></div>
          <div className="panel-body">
            <div className="row">
              <input
                className="mini-search"
                style={{ flex: 1, minWidth: 260 }}
                placeholder="/Users/you/notes 或 Obsidian vault 路径"
                value={path}
                onChange={(e) => setPath(e.target.value)}
              />
              <button className="btn btn-primary" onClick={() => path.trim() && add.mutate(path.trim())}>接入</button>
            </div>
            {add.error && <p className="muted">接入失败：{String(add.error)}</p>}
            <ul className="list" style={{ marginTop: 10 }}>
              {(sources.data ?? []).map((s) => (
                <li key={s.id}>
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <span className="mono">{s.path}</span>
                    <button className="btn" onClick={() => sync.mutate(s.id)}>同步</button>
                  </div>
                </li>
              ))}
              {(sources.data ?? []).length === 0 && <li className="muted">还没有接入任何文件夹。</li>}
            </ul>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>热词词典</h2></div>
          <div className="panel-body">
            <div className="row">
              <input
                className="mini-search"
                placeholder="添加热词，如：支付回调"
                value={word}
                onChange={(e) => setWord(e.target.value)}
              />
              <button className="btn" onClick={() => word.trim() && addWord.mutate(word.trim())}>添加</button>
            </div>
            <div className="row" style={{ marginTop: 8 }}>
              {(hotWords.data ?? []).map((w) => (
                <button key={w} className="tag" onClick={() => delWord.mutate(w)} title="点击删除">
                  {w} ×
                </button>
              ))}
              {(hotWords.data ?? []).length === 0 && <span className="muted">暂无热词。</span>}
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>运行模式与中国区用量</h2></div>
          <div className="panel-body">
            <ul className="kv">
              <li><span className="k">当前档位</span><span>本地（默认）</span></li>
              <li><span className="k">数据流向</span><span>全本地，不联网</span></li>
              <li><span className="k">允许外发</span><span>关闭</span></li>
            </ul>
            <p className="muted" style={{ marginBottom: 0 }}>
              云 API 与自部署配置、预算、能力探测与本地模型管理待模型层接线后在此页开放。
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
```

- [ ] **步骤 2：创建 `frontend/src/pages/AboutPage.tsx`**

```tsx
export default function AboutPage() {
  const agents = [
    ["LibrarianAgent", "v1 核心", "主题页、相关笔记、去重合并建议、摘要归纳"],
    ["CaptureAgent", "理解", "语音、文字、图片入库时整理成结构化笔记，抽取待办，关联旧笔记"],
    ["QueryAgent", "检索", "多步工具调用，回答带引用与音频时间点"],
    ["ProactiveAgent", "主动", "每日简报、每周复盘、遗漏提醒、偶遇回顾"],
    ["ComposerAgent", "产出", "v1 只产出每周复盘与主题总结"],
    ["Human-in-the-loop", "守门", "写操作走审批，可撤销，原文可核对"],
  ];

  return (
    <div className="page">
      <header className="topbar"><h1>产品全景</h1></header>
      <section className="content page">
        <p className="page-sub">
          给「笔记很多但不整理」的个人用户，在本地把 Markdown 笔记库和日常语音笔记整理成可检索、有关联、能回顾的知识体系。
        </p>
        <div className="grid-2">
          {agents.map(([name, role, desc]) => (
            <div key={name} className="panel">
              <div className="panel-head">
                <h2>{name}</h2>
                <span className="pill">{role}</span>
              </div>
              <div className="panel-body">{desc}</div>
            </div>
          ))}
        </div>
        <div className="panel">
          <div className="panel-head"><h2>技术边界</h2></div>
          <div className="panel-body">
            <p style={{ marginTop: 0 }}>本地 Web 服务 · React + Vite · FastAPI · SQLite（FTS5）· LangGraph · 本地 CPU 模型 / 自部署 / 云 API 三档可切换。</p>
            <p className="muted" style={{ marginBottom: 0 }}>
              v1 不做：多用户、多端同步、手机端 / PWA、Word / PDF 导入、实时语音对话、WebDAV、MCP 对外集成。
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
```

- [ ] **步骤 3：创建 `frontend/src/pages/OnboardingPage.tsx`**

```tsx
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { addSource, fastOrganize, uploadVoice } from "../api";

export default function OnboardingPage() {
  const navigate = useNavigate();
  const [step, setStep] = useState(1);
  const [path, setPath] = useState("");
  const [message, setMessage] = useState("");

  const add = useMutation({
    mutationFn: (p: string) => addSource(p),
    onSuccess: (res) => {
      setMessage(`已扫描 ${res.sync.added} 条笔记`);
      setStep(3);
    },
    onError: (err) => setMessage(`接入失败：${String(err)}`),
  });

  const organize = useMutation({
    mutationFn: () => fastOrganize(),
    onSuccess: (res) => {
      setMessage(`已索引 ${res.notes_indexed} 条笔记 / ${res.chunks_indexed} 个片段`);
      setStep(4);
    },
    onError: (err) => setMessage(`整理失败：${String(err)}`),
  });

  const voice = useMutation({
    mutationFn: (f: File) => uploadVoice(f),
    onSuccess: () => {
      setMessage("语音链路正常");
      setStep(5);
    },
    onError: (err) => setMessage(`录音测试失败：${String(err)}`),
  });

  return (
    <div className="app" style={{ gridTemplateColumns: "minmax(0, 1fr)" }}>
      <main className="workspace">
        <header className="topbar"><h1>首次启动向导 · 第 {step} / 5 步</h1></header>
        <section className="content">
          <div className="panel" style={{ maxWidth: 720, margin: "0 auto" }}>
            <div className="panel-body" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {step === 1 && (
                <>
                  <h2 className="page-title">选择 Markdown 笔记文件夹</h2>
                  <p className="page-sub">只读接入，不会修改原文件；也可以先跳过，之后在「模型与设置」里再接。</p>
                  <input
                    className="mini-search"
                    placeholder="/Users/you/notes"
                    value={path}
                    onChange={(e) => setPath(e.target.value)}
                  />
                  <div className="row">
                    <button className="btn btn-primary" onClick={() => setStep(2)}>下一步</button>
                    <button className="btn" onClick={() => setStep(5)}>先跳过</button>
                  </div>
                </>
              )}
              {step === 2 && (
                <>
                  <h2 className="page-title">接入并扫描</h2>
                  <p className="mono muted">{path || "（未填写路径）"}</p>
                  <div className="row">
                    <button className="btn btn-primary" disabled={!path.trim() || add.isPending} onClick={() => add.mutate(path.trim())}>
                      接入
                    </button>
                    <button className="btn" onClick={() => setStep(1)}>返回</button>
                  </div>
                </>
              )}
              {step === 3 && (
                <>
                  <h2 className="page-title">选择整理方式</h2>
                  <p className="page-sub">快速整理：全文索引 + 向量化 + 双链解析，不调用 LLM，几秒完成。</p>
                  <div className="row">
                    <button className="btn btn-primary" disabled={organize.isPending} onClick={() => organize.mutate()}>
                      开始快速整理
                    </button>
                    <button className="btn" onClick={() => setStep(4)}>跳过整理</button>
                  </div>
                </>
              )}
              {step === 4 && (
                <>
                  <h2 className="page-title">录一段示例语音</h2>
                  <p className="page-sub">验证「录音 → 转写 → 整理 → 回放」整条链路；也可以跳过。</p>
                  <label className="btn">
                    选择音频文件测试
                    <input
                      type="file"
                      accept="audio/*"
                      hidden
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) voice.mutate(f);
                      }}
                    />
                  </label>
                  <div className="row">
                    <button className="btn" onClick={() => setStep(5)}>跳过</button>
                  </div>
                </>
              )}
              {step === 5 && (
                <>
                  <h2 className="page-title">准备就绪</h2>
                  <p className="page-sub">进入工作台，开始整理你的笔记。</p>
                  <button className="btn btn-primary" onClick={() => navigate("/")}>进入工作台</button>
                </>
              )}
              {message && <p className="muted">{message}</p>}
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
```

---

## 任务 7：构建与联调

- [ ] **步骤 1：类型检查与构建**

运行：
```bash
cd frontend && pnpm build
```
预期：`tsc --noEmit` 无报错，`vite build` 输出 `dist/`，退出码 0。

- [ ] **步骤 2：前端测试**

运行：
```bash
cd frontend && pnpm test
```
预期：2 个测试文件 PASS。

- [ ] **步骤 3：端到端联调**

运行：
```bash
SHIYU_DATA_DIR=/tmp/shiyu-dev ./scripts/dev.sh
```
预期：
- 打开 `http://localhost:5173`，可见侧边导航 7 个入口与服务状态；
- 「模型与设置」里接入一个 Markdown 文件夹 → 工作台点「快速整理」→ 笔记库能看到笔记与主题/待整理切换；
- 打开一条语音笔记，点击转写片段能跳转播放并高亮；

---

## 完成标准

- `cd frontend && pnpm build` 与 `pnpm test` 均通过；
- 7 个页面 + 首次启动向导可访问，路由与侧边导航一致；
- 笔记库三视图（全部 / 主题 / 待整理）、详情正文/双链/标签/转写/音频回放可用；
- 语音笔记点击转写片段跳转播放，播放时当前片段高亮；
- 问答带引用并可跳转笔记；简报页可生成每日 / 每周内容；
- 设置页支持 Markdown 文件夹接入与同步、热词增删；
- 没有执行 `git init`，没有产生任何 commit。
