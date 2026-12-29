# 归笺 · 个人笔记归纳 Agent

本地运行的个人笔记整理助手：接入本地 Markdown 笔记库与语音，做归纳总结、建立关联、技术笔记审查、缺失知识点草稿生成，并支持与 LLM 流式对话、TTS 朗读。

## 目录结构

```
backend/                 FastAPI + SQLite（FTS5）+ LangGraph Agent
  app/                   业务代码（api_*.py 路由、agents/ 五类 Agent、markdown/ 解析接入）
  migrations/            SQL 迁移（001~007）
  tests/                 pytest 测试
  deploy/                部署到 GPU 服务器的辅助服务（TTS 桥接、Embedding 服务）
frontend/                React 18 + TypeScript + Vite
  src/pages/             各页面
  src/components/        通用组件（笔记详情、技术审查区块、布局）
  src/lib/              工具（TTS 播放、录音、时间戳高亮、格式化）
scripts/
  dev.sh                 一键启动后端 + 前端
  tunnel.sh              建立到 GPU 服务器的 SSH 端口转发
docs/                    设计规格、实现计划、静态产品页
```

## 快速开始

### 1. 建立模型隧道（可选的远程 GPU 服务器）

如果你有可用的 GPU 服务器，把模型服务部署在上面，再用 SSH 隧道映射到本机：

| 端口 | 服务 |
| --- | --- |
| 8000 | vLLM（`qwen3-4b`，OpenAI 兼容） |
| 8001 | ASR（`whisper-large-v3-turbo`，OpenAI 兼容 `/v1/audio/transcriptions`） |
| 8802 | TTS 桥接（OpenAI 兼容 `/v1/audio/speech` + SSE `/v1/audio/speech/stream`） |
| 8003 | Embedding（`bge-small-zh-v1.5`，CPU，OpenAI 兼容 `/v1/embeddings`） |

```bash
export SHIYU_GPU_HOST=<你的 GPU 服务器地址>
export SHIYU_GPU_SSH_PORT=80        # 按实际 SSH 端口设置
export SHIYU_GPU_USER=root          # 按实际用户名设置
./scripts/tunnel.sh
```

不填环境变量直接运行 `scripts/tunnel.sh` 会报错提示，不会连接任何写死的地址。

### 2. 启动应用

```bash
./scripts/dev.sh
# 后端: http://127.0.0.1:8787
# 前端: http://localhost:5173
```

数据目录默认 `~/shiyu/`，可用环境变量 `SHIYU_DATA_DIR` 覆盖。

### 3. 首次配置（已配置过可跳过）

打开「模型与设置」，在「能力配置」里为各能力填 base_url / 模型名：

| 能力 | 类型 | base_url | 模型名 |
| --- | --- | --- | --- |
| LLM | 自部署（OpenAI 兼容） | `http://127.0.0.1:8000/v1` | `qwen3-4b` |
| ASR | 自部署（OpenAI 兼容） | `http://127.0.0.1:8001/v1` | `whisper-large-v3-turbo` |
| TTS | 自部署（OpenAI 兼容） | `http://127.0.0.1:8802/v1` | `tts-local` |
| Embedding | 自部署（OpenAI 兼容） | `http://127.0.0.1:8003/v1` | `bge-small-zh-v1.5` |

本机回环地址不需要打开「允许外发」；云 API 或远程地址需要开启外发开关并设置月度预算。

> 说明：本项目是个人自学的实验项目，不依赖任何公司的代码、服务、域名或数据；如需接入远程模型，请使用你自己的机器或你选择的公有云 API。

## 功能地图

| 页面 | 功能 |
| --- | --- |
| 工作台 | 快速整理 / 深度整理、最近笔记、今日待办、快速记录（文字 / 录音 / 上传音频 / 上传图片 OCR） |
| 笔记库 | 全部 / 主题 / 待整理 / 待审查；笔记详情含技术审查、双链、标签、语音转写与时间戳回放、朗读 |
| 草稿箱 | 审查生成的缺失知识点草稿：编辑 → 确认入库 / 删除 |
| 审批 | Human-in-the-loop：合并 / 改写 / 创建主题等待审批项 |
| 对话 | 流式多轮对话（结合笔记 / 自由讨论）、多会话、引用跳转 |
| 简报 | 每日简报、每周复盘草稿、朗读（流式 TTS）、主题重建 |
| 模型与设置 | 运行档位、五类能力配置与测试连接、任务路由、定时任务、数据导出/备份、Markdown 接入、热词词典、本地模型文件、语音实时可用性 |

## 常用命令

```bash
# 后端测试
cd backend && uv run pytest -q

# 前端测试与构建
cd frontend && pnpm test && pnpm build

# 强制重建索引/向量（换 embedding 模型后）
curl -X POST http://127.0.0.1:8787/api/organize/fast -H 'Content-Type: application/json' -d '{"force": true}'
```

## 说明

- 原 Markdown 文件只读，所有派生数据（索引、摘要、主题、向量）存在 `~/shiyu/` 下的 SQLite 与文件中。
- 草稿确认入库后写入软件自己的笔记库（`note_type='generated'`），不写回原 Markdown 文件夹。
- 定时任务默认开启：每日简报 08:00、每周复盘周日 20:00（可在设置页关闭或改时间）。
- 「语音实时对话」目前只做了可用性条件检查（需 GPU 自部署或云 API），实时音频链路未实装。


## 开源许可证

本项目以 [MIT License](LICENSE) 开源。这是一个**个人自学的实验项目**，仅用于学习与个人使用，与任何公司无关；不包含、也不依赖任何公司的内部代码、服务、域名、账号或数据。

> 如果你也使用公司设备或公司网络，请先确认你与雇主之间的协议（保密、竞业、知识产权归属等）再推送或开源。
