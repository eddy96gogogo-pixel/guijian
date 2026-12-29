<div align="center">
  <img src="docs/assets/banner.svg" alt="归笺 · Guijian" width="100%">

  # 归笺 · Guijian

  **把散落的 Markdown 与语音，归拢成一笺可检索、有关联的知识**

  <p>
    本地运行的<strong>个人笔记归纳 Agent</strong>：接入你的 Markdown 笔记库与语音，做归纳总结、建立关联、
    技术笔记审查、缺失知识点草稿生成，并支持与 LLM 流式对话、全双工语音通话与朗读。
  </p>

  [![License](https://img.shields.io/badge/License-MIT-4f46e5.svg?style=for-the-badge)](LICENSE)
  [![Python](https://img.shields.io/badge/Python-3.12-3776ab.svg?style=for-the-badge&logo=python&logoColor=white)](backend/pyproject.toml)
  [![FastAPI](https://img.shields.io/badge/FastAPI-0.1-009688.svg?style=for-the-badge&logo=fastapi&logoColor=white)](backend/app/main.py)
  [![React](https://img.shields.io/badge/React-18-61dafb.svg?style=for-the-badge&logo=react&logoColor=black)](frontend/package.json)
  [![LangGraph](https://img.shields.io/badge/LangGraph-Agent-4f46e5.svg?style=for-the-badge)](backend/app/agents)
  [![SQLite](https://img.shields.io/badge/SQLite-FTS5-003b57.svg?style=for-the-badge&logo=sqlite&logoColor=white)](backend/migrations)

  <sub>个人自学项目 · 与任何公司无关 · 不含任何公司代码 / 服务 / 数据</sub>
</div>

---

## 📖 目录

- [项目简介](#-项目简介)
- [核心能力](#-核心能力)
- [界面预览](#-界面预览)
- [系统架构](#-系统架构)
- [Agent 分工](#-agent-分工)
- [项目结构](#-项目结构)
- [快速开始](#-快速开始)
- [模型层：三条路线](#-模型层三条路线)
- [数据与隐私](#-数据与隐私)
- [测试](#-测试)
- [已知边界与路线图](#-已知边界与路线图)
- [许可证与声明](#-许可证与声明)

---

## 🧭 项目简介

大多数人都有一个「只记不整理」的笔记库：Markdown 文件越攒越多，却很少回头读；
想法之间没有联系，写过的技术笔记也没人核对对错。

**归笺**就是为这类人做的个人 Agent：

| 你遇到的问题 | 归笺做的事 |
| --- | --- |
| 笔记很多，但翻不动、找不到 | 只读接入本地 Markdown 文件夹，全文 + 向量混合检索 |
| 笔记之间没有关联 | 自动归纳主题页、相关笔记、双链解析 |
| 想法散乱、不成体系 | 快速整理 + 深度整理（摘要 / 标签 / 待办 / 主题） |
| 技术笔记不确定有没有错误、漏洞、缺失 | **ReviewerAgent** 检索相关笔记做对照审查，给出 `gap / error / missing` 与证据 |
| 缺了的知识点懒得补 | 按审查结果生成**知识点笔记草稿**，你确认后才入库 |
| 想围绕笔记问问题、讨论技术 | **ChatAgent** 流式多轮对话（结合笔记 / 自由讨论），回答带引用 |
| 不想打字 | 录音 / 音频 → 带时间戳的 ASR 转写 → 可编辑的转写文本 → 原文回放 |
| 听比读省力 | 笔记 / 简报流式 TTS 朗读，支持**全双工语音通话**（说话可打断） |

> 本项目是**个人自学的实验项目**，单用户、本地优先，不依赖任何公司的代码、服务、域名或数据。

---

## ✨ 核心能力

- **多源输入**：Markdown 文件夹只读接入（增量同步）、录音 / 上传音频（ASR 带时间戳）、图片 OCR、文字输入
- **归纳整理**：快速整理（FTS 索引 + 向量化 + 双链解析）、深度整理（LLM 生成摘要 / 要点 / 标签 / 待办）
- **关联与主题**：主题页、相关笔记、`[[双链]]` 解析、待整理队列、去重合并建议
- **技术笔记审查**：判定技术笔记（代码块 / 技术标签 / 手动标记）→ 检索相关笔记 → RAG 对照审查 → 问题清单 + 证据 + 严重程度；无证据的结论标注「建议人工复核」
- **缺失笔记草稿**：勾选 `missing` 项，按你的要求生成笔记草稿 → 草稿箱编辑 → 确认入库（`note_type='generated'`，不写回原文件夹）
- **流式对话**：多会话、SSE 逐字流式、「结合笔记 / 自由讨论」两种模式、回答带引用可跳转
- **语音体验**：
  - 语音笔记转写支持**人工编辑**（ASR 不准确时逐段修改）
  - **原文回放**：点击转写片段跳转播放，播放时当前片段高亮
  - **流式朗读**：笔记详情 / 简报页 / 对话回复，边合成边播放
  - **全双工语音通话**：持续 VAD 聆听 → 自动切句转写 → 流式回答 → 按句流式朗读，**开口即可打断**
- **主动回顾**：每日简报（08:00）、每周复盘（周日 20:00）定时生成，可开关 / 改时间
- **待办与审批**：自动抽取待办；Human-in-the-loop 审批队列（合并 / 改写 / 创建主题）
- **数据可控**：导出 Markdown、带时间戳目录的本地备份（`shiyu.db` + `notes/`）
- **模型可插拔**：五类能力（LLM / ASR / TTS / Embedding / OCR）独立配置，支持内置 CPU 模型、自部署 OpenAI 兼容服务、云厂商 API 三档

---

## 🖼️ 界面预览

| 工作台 | 笔记库 & 技术审查 |
| --- | --- |
| ![工作台](docs/assets/screenshot-home.png) | ![笔记库](docs/assets/screenshot-notes.png) |
| **对话** | **模型与设置** |
| ![对话](docs/assets/screenshot-chat.png) | ![设置](docs/assets/screenshot-settings.png) |

页面一览：

| 页面 | 能力 |
| --- | --- |
| 工作台 | 快速整理 / 深度整理、最近笔记、今日待办、快速记录（文字 / 录音 / 上传音频 / 上传图片 OCR） |
| 笔记库 | 全部 / 主题 / 待整理 / 待审查；详情含技术审查、双链、标签、转写编辑、时间戳回放、朗读 |
| 草稿箱 | 审查生成的缺失知识点草稿：编辑 → 确认入库 / 删除 |
| 审批 | Human-in-the-loop：合并 / 改写 / 创建主题等待审批项 |
| 对话 | 流式多轮对话、多会话、引用跳转、语音通话 |
| 简报 | 每日简报、每周复盘草稿、流式朗读、主题重建 |
| 模型与设置 | 运行档位、五类能力配置与测试连接、任务路由、定时任务、数据导出 / 备份、Markdown 接入、热词词典、本地模型文件、语音可用性 |

---

## 🏗️ 系统架构

```mermaid
flowchart TB
    subgraph UI["前端 · React 18 + TypeScript + Vite"]
        U1["工作台 / 笔记库 / 草稿箱 / 审批"]
        U2["对话（流式文字 · 全双工语音）"]
        U3["简报 / 待办 / 模型与设置"]
    end

    subgraph API["本地服务 · FastAPI · 127.0.0.1:8787"]
        R1["api_notes / api_organize / api_voice"]
        R2["api_agents / api_v2 / api_settings / api_data / api_images"]
        Q["后台任务：jobs 队列 · 定时任务调度"]
    end

    subgraph AG["Agent 层 · LangGraph（状态图）"]
        A1["CaptureAgent · 入库整理"]
        A2["LibrarianAgent · 主题 / 关联"]
        A3["ReviewerAgent · 技术审查（RAG）"]
        A4["ComposerAgent · 周报 / 草稿"]
        A5["ChatAgent · 流式对话"]
        A6["ProactiveAgent · 简报"]
        A7["Human-in-the-loop · 审批 / 撤销"]
    end

    subgraph ML["模型层 · 能力接口 + 路由 / 降级 / 探测"]
        M1["内置 CPU（llama-server / ONNX）"]
        M2["自部署（OpenAI 兼容）"]
        M3["云厂商 API（BYOK · 预算）"]
    end

    DB[("SQLite · FTS5 全文 + 向量 + 音频 / 图片")]

    UI --> API
    API --> AG
    AG --> ML
    API --> DB
    AG --> DB
```

**数据流**：输入（Markdown / 音频 / 图片 / 文字）→ 解析与索引（FTS5 trigram + 向量）→ Agent 处理（整理 / 关联 / 审查 / 生成）→ 派生数据落 SQLite → 前端展示；原 Markdown 文件始终只读。

---

## 🤖 Agent 分工

| Agent | 角色 | 职责 |
| --- | --- | --- |
| **CaptureAgent** | 理解 | 语音 / 文字 / 图片入库时整理为结构化笔记，抽取待办，关联旧笔记 |
| **LibrarianAgent** | 管家（核心） | 主题页、相关笔记、去重合并建议、归纳总结 |
| **ReviewerAgent** | 审查 | 技术笔记 RAG 审查：检索本地相关笔记做对照，输出 `gap / error / missing` + 证据 + 严重程度 |
| **ComposerAgent** | 产出 | 每周复盘、主题总结、缺失知识点笔记草稿 |
| **ChatAgent** | 沟通 | 流式多轮对话（文字 / 语音），工具调用（检索 / 读笔记 / 查转写 / 列待办），回答带引用 |
| **ProactiveAgent** | 主动 | 每日简报、每周复盘、遗漏提醒、偶遇回顾 |
| **Human-in-the-loop** | 守门 | 合并 / 改写 / 创建主题等写操作走审批，可撤销，原文可核对 |

> 设计上不是每个 Agent 都做自由工具循环：**ChatAgent** 是唯一的多步工具循环；其余 Agent 是固定管线 + 结构化 JSON 输出，更快、更可控、更容易测试，也适配本地小模型。

---

## 🗂️ 项目结构

```text
guijian/
├── backend/                        FastAPI + SQLite + LangGraph
│   ├── app/
│   │   ├── main.py                 应用入口与路由注册、启动时组装模型运行时
│   │   ├── config.py / db.py       配置（数据目录 / 端口）、SQLite 连接与迁移执行器
│   │   ├── capabilities.py         五类能力接口与统一结果 / 错误类型
│   │   ├── model_store.py          模型配置、档位、外发开关、预算、路由、能力档案
│   │   ├── openai_compat.py        OpenAI 兼容适配器（LLM / Embedding / ASR / TTS / OCR）
│   │   ├── probe.py                测试连接与能力探测
│   │   ├── routing.py              任务路由与「主选 → 本地兜底」降级链
│   │   ├── runtime.py              运行时组装（chat_fn / asr_fn / tts_fn / embed_fn / ocr_fn）
│   │   ├── local_engine.py         硬件检测、模型推荐、llama-server 子进程管理
│   │   ├── markdown/               Markdown 解析（frontmatter / 标签 / 双链 / 切块）与只读扫描同步
│   │   ├── indexing.py              FTS5 索引写入
│   │   ├── search.py               关键词 / 向量 / RRF 混合检索
│   │   ├── organize.py / deep_organize.py   快速整理 / 深度整理
│   │   ├── asr.py / audio_store.py / voice_notes.py / tts.py / hot_words.py / prune.py   语音链路
│   │   ├── exporter.py              导出 Markdown 与本地备份
│   │   ├── jobs.py                  后台任务队列
│   │   ├── scheduler.py             定时任务（每日简报 / 每周复盘）
│   │   ├── agents/
│   │   │   ├── capture.py           CaptureAgent
│   │   │   ├── librarian.py         LibrarianAgent
│   │   │   ├── reviewer.py          ReviewerAgent
│   │   │   ├── composer.py          ComposerAgent
│   │   │   ├── proactive.py         ProactiveAgent
│   │   │   ├── query.py / chat.py   QueryAgent / ChatAgent
│   │   │   ├── drafts.py            草稿仓库与确认入库
│   │   │   ├── approvals.py         Human-in-the-loop 审批
│   │   │   ├── tools.py             查询工具（search_notes / read_note / get_transcript / list_todos）
│   │   │   ├── runtime.py           chat_fn 构建与 JSON 解析
│   │   │   └── voice_realtime.py    语音实时可用性检查
│   │   └── api_*.py                 REST / SSE 路由（notes / organize / voice / agents / v2 / settings / images / data）
│   ├── migrations/                  SQL 迁移（001~007）
│   ├── tests/                       pytest 测试（216 个）
├── frontend/                       React 18 + TypeScript + Vite
│   ├── src/
│   │   ├── pages/                   工作台 / 笔记库 / 草稿箱 / 审批 / 对话 / 简报 / 待办 / 设置 / 产品全景 / 首次向导
│   │   ├── components/              Layout / NoteDetail / ReviewBlock
│   │   ├── lib/                     tts / ttsQueue / vad / recorder / highlight / format
│   │   └── api.ts                   接口封装（含 SSE 流式读取）
│   └── package.json
├── scripts/
│   ├── dev.sh                       一键启动后端 + 前端
├── docs/
│   ├── assets/                      README 横幅与界面截图
├── LICENSE                          MIT
└── README.md
```

---

## 🚀 快速开始

### 环境要求

- Python 3.12（`uv` 管理）
- Node 22 + pnpm
- 一个 OpenAI 兼容的模型服务或云 API（见下方「模型层：三条路线」与「推荐模型」）

### 1. 启动

```bash
# 启动后端（127.0.0.1:8787）与前端（localhost:5173）
./scripts/dev.sh
```

数据目录默认 `~/shiyu/`，可用环境变量 `SHIYU_DATA_DIR` 覆盖。

### 2. 配置模型

打开 http://localhost:5173 → 「模型与设置」→「能力配置」，为各能力填 base_url / 模型名（或选云厂商 API 并填 key）：

| 能力 | 类型 | base_url 示例 | 模型名示例 |
| --- | --- | --- | --- |
| LLM | 自部署（OpenAI 兼容） | `http://127.0.0.1:8000/v1` | `qwen3-4b` |
| ASR | 自部署（OpenAI 兼容） | `http://127.0.0.1:8001/v1` | `whisper-large-v3-turbo` |
| TTS | 自部署（OpenAI 兼容） | `http://127.0.0.1:8802/v1` | `tts-local` |
| Embedding | 自部署（OpenAI 兼容） | `http://127.0.0.1:8003/v1` | `bge-small-zh-v1.5` |
| OCR | 云视觉 / 自部署 | 按你的服务填写 | — |

本机回环地址不需要打开「允许外发」；云 API 或远程地址需要开启外发开关并设置月度预算。
配好后点「测试连接」可探测流式 / JSON / 工具调用 / 向量维度并缓存能力档案。

### 3. 接入笔记

「模型与设置」→「Markdown 接入（只读）」填本地 Markdown 文件夹（或 Obsidian vault）路径 → 接入；
回到「笔记库」点「快速整理」建索引，之后打开任意笔记即可「审查」、生成草稿、在「对话」里提问。

### 常用命令

```bash
# 后端测试
cd backend && uv run pytest -q

# 前端测试与构建
cd frontend && pnpm test && pnpm build

# 强制重建索引 / 向量（换 embedding 模型后）
curl -X POST http://127.0.0.1:8787/api/organize/fast \
  -H 'Content-Type: application/json' -d '{"force": true}'
```

---

## 🔌 模型层：三条路线

五类能力（LLM / ASR / TTS / Embedding / OCR）统一抽象为接口，上层 Agent 只调用能力接口，不关心底层是谁：

| 路线 | 面向 | 说明 |
| --- | --- | --- |
| **内置本地 CPU** | 无 GPU 的普通用户 | 自动检测硬件并推荐达标的 CPU 模型（ONNX / ggml 运行时） |
| **自部署（OpenAI 兼容）** | 有自有算力 / 内网 | vLLM、Ollama、LM Studio、llama.cpp server 等，填 base_url 即可；本机回环地址免外发开关 |
| **云厂商 API** | 想用更强模型 | BYOK，支持月度预算，超预算自动回退本地 |

- **能力探测**：配置后「测试连接」，检查连通 / 鉴权 / 流式 / JSON / 工具调用 / embedding 维度，缓存为能力档案
- **任务路由**：轻任务（单条整理）默认本地；重任务（归纳 / 问答 / 周报）跟随运行档位；可强制本地 / 当前配置
- **降级链**：主选失败自动用本地兜底；外部服务不可用不影响本地功能
- **隐私**：默认全本地；「允许向外部模型服务发送笔记内容」开关默认关闭

---

## 🎙️ 语音链路：传输 × ASR 来源

全双工语音支持两种传输方式与三种 ASR 来源，在「模型与设置 → 实时语音链路」里切换：

| 维度 | 可选值 | 说明 |
| --- | --- | --- |
| 传输方式 | **WebSocket**（默认） | 自定义事件协议（`utterance_start` / PCM / `utterance_end`），浏览器端 VAD 切句 |
| 传输方式 | **WebRTC**（aiortc） | 浏览器原生 AEC/降噪 + UDP 媒体传输；服务端做 VAD 与流式转写，远端 VAD 触发打断 |
| ASR 来源 | 整句转写（兜底） | 任何 OpenAI 兼容转写接口都可用；说话中周期性出 partial，结束时出 final |
| ASR 来源 | 自部署流式 ASR | 连接自建流式 ASR 网关（WebSocket），真正的增量 partial / final |
| ASR 来源 | 云实时 ASR | OpenAI Realtime 协议兼容（`intent=transcription`）；需要开启「允许外发」 |

- 打断：说话起点即触发（WS 由前端 VAD，WebRTC 由服务端 VAD），会同时中止 SSE 回答与 TTS 播放
- 回答：流式文本 + 分句流式 TTS（`/api/tts/stream`），按句立即朗读
- 任意链路失败会自动降级到整句转写兜底

## 🧠 推荐模型

以下模型是各能力已验证可用的推荐选型（接入方式：OpenAI 兼容接口 / 内置运行时 / 云 API，按需选择）：

| 能力 | 推荐模型 |
| --- | --- |
| LLM | Qwen3-4B-Instruct（小显存/CPU）、Qwen3-32B、DeepSeek 系列（云 API） |
| ASR（整句） | whisper-large-v3-turbo |
| ASR（流式） | FunASR Paraformer-zh streaming / SenseVoice（中文，带热词）；sherpa-onnx zipformer（多语言） |
| TTS | Kokoro-82M（CPU）/ CosyVoice2（GPU） |
| Embedding | bge-small-zh-v1.5 |
| OCR | RapidOCR / 云端视觉模型 |

> 具体部署方式由使用者按自己的环境决定，本项目只做统一接入适配；仓库不包含部署方案。

## 🔐 数据与隐私

- **单用户、单机**，数据全部在 `~/shiyu/`（SQLite + 音频 + 图片 + TTS 缓存）
- **原 Markdown 文件只读**，绝不修改；派生数据（索引、摘要、主题、向量）独立存放
- **草稿确认后**写入软件自己的笔记库（`note_type='generated'`），不写回原文件夹
- 所有写操作（合并 / 改写 / 创建主题）走审批，可撤销
- ASR 转写文本可人工编辑，原文与音频永久保留（音频默认 90 天后可清理，转写保留）
- 全套模型可在本地运行；联网只发生在你主动启用云 API 或远程自部署时

---

## 🧪 测试

```bash
cd backend && uv run pytest -q        # 246 passed
cd frontend && pnpm test              # 8 passed（6 个测试文件）
cd frontend && pnpm build             # 构建通过
```

- 后端使用 pytest + `httpx.MockTransport` / 假 `chat_fn` 做离线测试，不依赖真实模型
- 前端使用 vitest 测试纯函数与 TTS 播放队列

---

## 🗺️ 已知边界与路线图

**v1 明确不做**：多用户 / 多端同步、手机端 / PWA、Word/PDF 导入、外部文档检索、WebDAV、MCP 对外集成、自动写回原 Markdown 文件。

**后续可做**：

- OCR 图片理解（当前需自行配置 OCR 能力）
- 内置 CPU 模型的一键下载与管理界面
- 更完整的 Composer 产出（文章、邮件、会议纪要）
- 多语言翻译、说话人分离

---

## 📄 许可证与声明

本项目以 [MIT License](LICENSE) 开源。

这是一个**个人自学的实验项目**，仅用于学习与个人使用，与任何公司无关；不包含、也不依赖任何公司的内部代码、服务、域名、账号或数据。

> 如果你也使用公司设备或公司网络，请先确认你与雇主之间的协议（保密、竞业、知识产权归属等）再推送或开源。

---

<div align="center">
  <sub>归笺 · Guijian — 把散落的笔记，归拢成一笺</sub>
</div>
