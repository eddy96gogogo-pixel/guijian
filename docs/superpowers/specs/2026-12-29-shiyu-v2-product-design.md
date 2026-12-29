# 归笺· 笔记归纳 Agent — v2 产品设计（需求重规划）

- 日期：2026-12-29
- 状态：需求已对齐，待用户确认
- 关系：本文件是需求重规划后的最新设计；与 `2026-12-29-shiyu-v1-product-design.md` 冲突处，以本文件为准。未提及的模型层、隐私、导入、语音转写等设计沿用 v1 及技术栈附录。

---

## 1. 产品定位

### 1.1 一句话

一个用于归纳总结个人笔记的 Agent：输入以 Markdown 和音频为主（可扩展多源），把笔记整理清楚、建立关联，对技术笔记做审查，并能在缺失时生成知识点笔记草稿，还支持和 LLM 实时沟通、讨论技术。

### 1.2 目标用户

个人用户，电脑里已积累较多笔记（Markdown 为主，也有录音），但平时只记不整理：

- 不会归纳总结，找不到笔记之间的联系；
- 笔记混乱、重复，需要被整理；
- 技术笔记写完后不确定有没有漏洞、错误、知识点缺失，需要审查和补全；
- 希望随时能和 LLM 围绕自己的笔记讨论技术。

### 1.3 使用约束（沿用）

- 单用户、单机，数据在个人电脑；
- 原 Markdown 文件只读，不改原文件；
- 默认全本地、开箱即用；联网只发生在用户主动启用云 API 或远程自部署时；
- 写操作走审批，可撤销；生成的技术知识点笔记先出草稿，用户确认后才入库。

---

## 2. 核心能力（六大块）

| # | 能力 | 说明 | 对应 Agent |
| --- | --- | --- | --- |
| 1 | 归纳总结 | 为笔记生成摘要、要点、标签；按主题归纳；生成每个阶段（周 / 主题）的复盘总结 | CaptureAgent / LibrarianAgent / ComposerAgent |
| 2 | 整理混乱笔记 | 去重合并建议、结构化重排、补全标签与双链、待整理队列 | LibrarianAgent |
| 3 | 建立关联 | 相似笔记、双链解析、主题归属、引用关系 | LibrarianAgent |
| 4 | 技术笔记审查 | 检索相关笔记做对照，找出笔记中的漏洞、错误、知识点缺失，给出严重程度与依据 | ReviewerAgent（新增） |
| 5 | 缺失知识点笔记生成 | 对审查出的缺失项，按用户要求生成知识点笔记草稿；用户编辑、确认后入库 | ComposerAgent |
| 6 | 与 LLM 实时沟通 | 围绕笔记讨论技术；文字流式多轮（本地 CPU 可用）；语音实时（需 GPU 自部署或云 API） | ChatAgent（由 QueryAgent 升级） |

输入来源：Markdown 文件夹（只读接入、增量同步）、音频（录音 / 上传 → 带时间戳 ASR）为主；文字输入、图片 OCR 保留。

---

## 3. 技术笔记审查（ReviewerAgent）

### 3.1 判定一条笔记是否「技术笔记」

满足任一条件即视为技术笔记（规则优先，其次可由 LLM 辅助判定）：

- 含代码块（``` 包围的片段）或常见代码特征（函数定义、命令行、配置片段）；
- 标签命中技术类关键词（代码、算法、后端、前端、数据库、网络、系统、AI 等）；
- 用户在笔记上手动标记「技术笔记」；
- 深度整理时 LLM 判断主题为技术内容。

### 3.2 审查流程（方案 B：检索增强）

1. **提取概念**：从待审查笔记中抽取关键技术术语 / 概念（LLM 或关键词）。
2. **检索相关笔记**：用这些概念在本地笔记库里做混合检索（FTS5 + 向量，RRF 融合），取 Top K 片段。
3. **对照审查**：把「待审查笔记全文 + 检索到的相关笔记片段」交给 LLM，要求输出结构化审查结果，且每条必须给出：
   - `kind`：`gap`（漏洞）/ `error`（错误）/ `missing`（缺失知识点）
   - `severity`：`high` / `medium` / `low`
   - `title`：一句话问题
   - `detail`：问题说明与理由
   - `suggestion`：修正或补充建议
   - `evidence`：引用到的本地笔记片段（note_id + chunk 摘要）或标记「LLM 自身知识」
4. **不确定性标注**：凡是没有本地笔记佐证的结论，标记「建议人工复核」，避免幻觉被当真。
5. **落库**：写入 `review_findings` 表，按笔记展示，可逐条处理（忽略 / 标记已修复 / 生成缺失笔记草稿）。

### 3.3 审查触发方式

- 手动：在笔记详情点「审查」；
- 批量：在「待审查」视图对选中的技术笔记批量审查（后台任务队列，可暂停 / 继续）；
- 不自动对所有笔记做审查，避免消耗。

### 3.4 外部文档（可选，后续）

v1 只检索本地笔记库；「可选外部文档」放到后续版本，接口预留 `evidence.source` 字段（`local_note` / `external_doc` / `llm_knowledge`）。

---

## 4. 缺失知识点笔记生成（草稿 → 确认 → 入库）

1. 用户在审查结果里勾选一个或多个 `missing`（缺失知识点）条目，选择「生成笔记草稿」，可附加要求（如「写详细一点」「带示例代码」）。
2. ComposerAgent 结合审查说明、引用到的笔记内容、用户要求，生成一篇笔记草稿：
   - 标题、大纲、正文（Markdown）、标签、建议关联的笔记；
   - 标注「由 Agent 根据审查生成」。
3. 草稿进入「草稿箱」，**不直接入库**。
4. 用户在草稿页可编辑、确认入库或删除草稿：
   - 确认入库：写入软件自己的笔记库（`notes`，`note_type='generated'`，不写回原 Markdown 文件夹），并自动建立与来源笔记的关联；
   - 拒绝：删除草稿，并把对应审查项标记为「已忽略」。
5. 入库后的草稿同样可以再被审查、被建立关联。

数据表新增 `drafts`（见第 8 节）。

---

## 5. 与 LLM 实时沟通（ChatAgent）

### 5.1 两种形态

| 形态 | 运行条件 | 交互 |
| --- | --- | --- |
| **文字流式多轮**（默认） | 本地 CPU 模型即可（`llama-server` 流式输出） | 聊天窗口，逐字流式输出；支持多轮上下文 |
| **语音实时对话** | **必须** GPU 自部署或云 API（实时语音接口） | 说话即答，流式 ASR + LLM + TTS，可打断 |

设置页会检查当前模型配置：只有配置了 GPU 自部署或云模型，语音实时入口才可用；否则显示「需 GPU 自部署或云 API」。

### 5.2 两种对话模式

- **自由讨论**：不强制检索笔记，直接讨论技术；
- **结合笔记**：自动调用检索工具（`search_notes` / `read_note` / `get_transcript`），回答带引用，可跳回原笔记或原音频时间点。

默认「结合笔记」，用户可在输入框上切换。

### 5.3 流式与持久化

- 文字对话走 **SSE** 流式输出，前端边收边渲染；
- 会话存 `conversations` / `messages` 表，支持多会话列表、重命名、删除；
- 每次回答附带引用（note_id + 可选音频时间点）；
- 语音实时对话使用 WebSocket 双向流（v1 仅在满足条件时启用）。

### 5.4 实现边界

- v1 先落地「文字流式多轮」完整可用；
- 「语音实时对话」按配置开启，依赖 GPU 自部署或云 API，不在 CPU 本地模型上支持；
- 实时对话中的写操作（如「帮我记一下」「生成一篇笔记」）走草稿 / 审批，不直接改原文件。

---

## 6. Agent 分工（v2）

| Agent | 角色 | 职责 |
| --- | --- | --- |
| **CaptureAgent** | 理解 | 语音、文字、图片入库时整理为结构化笔记，抽待办，关联旧笔记 |
| **LibrarianAgent** | 管家 · 核心 | 归纳总结、主题页、相关笔记、去重合并建议、整理混乱笔记、双链 |
| **ReviewerAgent**（新增） | 审查 | 技术笔记审查（RAG）：检索相关笔记 → 输出漏洞 / 错误 / 缺失知识点 + 证据 + 严重程度 |
| **ComposerAgent** | 产出 | 每周复盘、主题总结；根据审查缺失项生成知识点笔记草稿（草稿 → 确认 → 入库） |
| **ChatAgent** | 沟通 | 由 QueryAgent 升级：文字流式多轮对话、工具调用、引用；满足条件时支持语音实时对话 |
| **ProactiveAgent** | 主动 | 每日简报（TTS）、每周复盘、遗漏提醒、偶遇回顾、重复话题提示 |
| **Human-in-the-loop** | 守门 | 合并、改写、草稿入库等写操作走审批，可撤销，原文可核对 |

---

## 7. 页面调整

在 v1 七个页面的基础上：

1. **问答页 → 对话页**：流式多轮聊天，模式切换（自由讨论 / 结合笔记），会话列表，引用可跳转；有 GPU / 云配置时显示「语音实时」入口。
2. **笔记库**：
   - 笔记详情新增「技术审查」区块：问题清单（类型、严重程度、说明、建议、证据），每条可「生成缺失笔记草稿 / 忽略 / 标记已修复」；
   - 新增「待审查」视图：列出技术笔记与审查状态，支持批量审查。
3. **草稿箱**（新页面 / 入口）：列出待确认草稿，可编辑、确认入库、删除。
4. **模型与设置**：新增「语音实时对话」可用性检查（GPU 自部署 / 云 API 配置后才可用）。
5. 其余页面（工作台、待办、简报、产品全景、首次启动向导）沿用。

---

## 8. 数据表新增

```sql
CREATE TABLE IF NOT EXISTS review_findings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,              -- gap / error / missing
  severity TEXT NOT NULL,          -- high / medium / low
  title TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  suggestion TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '[]',
  needs_review INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open',   -- open / ignored / fixed / drafted
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drafts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,              -- missing_note
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  tags_json TEXT NOT NULL DEFAULT '[]',
  source_finding_id INTEGER REFERENCES review_findings(id) ON DELETE SET NULL,
  source_note_id INTEGER REFERENCES notes(id) ON DELETE SET NULL,
  status TEXT NOT NULL DEFAULT 'draft',  -- draft / accepted / rejected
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
  role TEXT NOT NULL,              -- user / assistant
  content TEXT NOT NULL,
  citations_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);
```

ReviewerAgent 的审查结果写入 `review_findings`；缺失笔记草稿写入 `drafts`；对话写入 `conversations / messages`。

---

## 9. v1 范围（重规划后）

### 9.1 v1 包含

- 多源输入：Markdown 只读接入与增量同步；音频上传 / 录音 → 带时间戳 ASR → 整理 → 原文回放；文字、图片 OCR；
- 归纳总结、整理混乱笔记、建立关联（主题页、相关笔记、双链、去重合并建议、待整理）；
- **技术笔记审查（RAG）**：审查报告、问题清单、证据引用；
- **缺失知识点笔记生成**：草稿 → 用户确认 → 入库（原子文件夹不改）；
- **文字流式多轮对话**：多会话、引用、两种模式；
- 每日简报 / 每周复盘、待办抽取、导出、首次启动向导；
- 模型层三条路线（内置 CPU / 自部署 / 云 API）、任务路由、降级、隐私开关、预算。

### 9.2 v1 条件启用

- **语音实时对话**：仅当配置了 GPU 自部署或云 API 时可用；本地 CPU 模型下不可用（UI 给出说明）。

### 9.3 v1 不做

- 外部文档检索（后续版本）；
- 在本地 CPU 模型上支持语音实时；
- 多用户、多端同步、手机端 / PWA、Word / PDF 导入、实时视频、WebDAV、MCP 对外集成；
- 自动把审查结论写回原 Markdown 文件。

---

## 10. 验收标准（v2 新增部分）

1. 技术笔记审查能命中本地相关笔记作为证据，并输出 `gap / error / missing` 三类问题，无证据的结论标注「建议人工复核」；
2. 对 `missing` 项可生成笔记草稿；草稿在用户确认前不出现在正式笔记库；确认后入 `notes` 且 `note_type='generated'`，原 Markdown 文件不变；
3. 文字对话支持流式输出、多轮上下文、会话持久化、引用跳转笔记；
4. 在未配置 GPU 自部署或云 API 时，语音实时入口不可用并给出说明；配置后可启用；
- 其余验收标准沿用 v1（原文件只读、增量更新、时间戳回放、降级、预算、Embedding 重建、写操作守门）。

---

## 11. 对已写实现计划的影响

| 计划 | 影响 |
| --- | --- |
| 01 项目骨架 | 无变化 |
| 02 数据模型与 Markdown | 无变化（新增表放独立迁移） |
| 03 模型层 | 增加流式对话所需能力（已支持 `/chat/completions` 流式）；语音实时需新增 GPU 自部署 / 云 API 条件检查 |
| 04 整理管线 | 无变化；审查流程复用 `search` |
| 05 语音链路 | 保留带时间戳转写 / TTS / 热词；语音实时对话为条件启用，后续计划补 |
| 06 LangGraph Agent | QueryAgent 升级为 ChatAgent（流式 + 多会话）；新增 ReviewerAgent 图；ComposerAgent 增加草稿生成 |
| 07 前端页面 | 问答页升级为流式对话页；笔记库加审查区块与待审查视图；新增草稿箱；设置页加语音实时可用性 |
| 08 v2 增量（已完成） | `2026-12-29-08-v2-reviewer-drafts-chat.md`：迁移 `007_v2.sql`、ReviewerAgent、草稿仓库与确认入库、多轮对话与 SSE 流式、语音实时可用性检查、v2 API 与前端升级 |

---

## 12. 待确认（如无异议按建议执行）

1. 语音实时对话在 v1 只做「条件启用」（有 GPU / 云配置才出现入口），不投入完整实时语音链路开发——建议如此，先保文字流式与审查；
2. 草稿确认入库后保存在软件自己的笔记库（`note_type='generated'`），不写回原 Markdown 文件夹——沿用只读原则；
3. 技术笔记判定沿用「代码块 / 技术标签 / 用户标记 / LLM 判断」规则，用户可在笔记详情手动标记。
