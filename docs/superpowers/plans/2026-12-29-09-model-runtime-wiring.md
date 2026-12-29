# 09 · 模型运行时接线与模型设置 API 实现计划

> **状态：已完成**（2026-12-29）。不执行 `git init`，不提交代码。

**目标：** 把模型层（计划 03）真正接到应用运行时：启动时按库里的模型配置组装 `chat_fn / asr_fn / tts_fn`，并提供模型设置 API 与前端配置界面，让整套功能脱离假模型可配置运行。

**架构：** `app/runtime.py` 的 `build_runtime(conn, data_dir)` 读取 `model_configs / 运行档位 / 外发开关 / 预算` 组装函数；`main.py` 在 lifespan 中调用并写入 `app.state`；`app/api_settings.py` 提供模型配置、运行时设置、任务路由、测试连接（探测）、硬件与推荐、运行时状态等接口；前端 `SettingsPage` 增加运行状态、能力配置（含 testing 连接）、本地模型与硬件区块。

**技术栈：** FastAPI + sqlite3 + 既有 `openai_compat.py` / `probe.py` / `model_store.py` / `local_engine.py`；前端 React + TanStack Query。

---

## 任务 1：运行时组装（`backend/app/runtime.py`）

- [x] `Runtime` dataclass：`chat_fn / asr_fn / tts_fn / blocking_reason`
- [x] `build_runtime(conn, data_dir, fallback=None)`：
  - LLM：`cloud` / `openai_compat` 配置 → `OpenAICompatAdapter`（云需外发开关打开且未超预算）；否则尝试内置本地 `llama-server`（`data_dir/models/llama-server` + `qwen3-4b-instruct-q4.gguf`）；缺文件时给出可读原因
  - ASR / TTS：`openai_compat` 配置且外发开关打开时接线；否则不可用
  - `fallback` 保留已注入函数（测试 / 上层注入）
- [x] `apply_runtime(app_state, runtime)` 写入 `app.state.chat_fn / asr_fn / tts_fn / runtime`
- [x] `main.py` lifespan 启动时调用

## 任务 2：模型设置 API（`backend/app/api_settings.py`）

- [x] `GET /api/settings/models`：五个能力的配置与能力档案 + 档位 / 外发 / 预算 / 路由 / 运行时状态与阻塞原因
- [x] `PUT /api/settings/models/{capability}`：保存配置并重建运行时（校验 capability / kind / base_url）
- [x] `GET/PUT /api/settings/runtime`：档位、外发开关、月度预算（校验非法档位）
- [x] `PUT /api/settings/routes`：轻 / 重任务路由（校验 route）
- [x] `POST /api/settings/probe`：测试连接并保存能力档案；不可达返回 `{ok:false,error}`
- [x] `GET /api/settings/hardware`：硬件检测 + 达标模型推荐
- [x] `GET /api/settings/runtime-status`：chat/asr/tts 是否就绪 + 阻塞原因
- [x] `main.py` 注册 `settings_router`

## 任务 3：前端模型与设置页

- [x] `api.ts` 追加 `fetchModelSettings / putModelConfig / putRuntimeSettings / probeModel / fetchHardware`
- [x] `SettingsPage.tsx` 新增：
  - 运行状态区块：档位切换、外发开关、月度预算、模型就绪与阻塞原因、本月用量
  - 能力配置区块：每个能力可选 内置本地 / 自部署 / 云厂商，填 base_url / 模型名 / API Key，保存、测试连接（显示流式 / JSON / 工具调用 / 向量维度探测结果）
  - 本地模型与硬件区块：CPU 架构、指令集、内存 / 磁盘、推荐模型
  - 保留 Markdown 接入、热词词典、语音实时可用性

## 任务 4：测试

- [x] `backend/tests/test_runtime.py`（5 个）：无配置阻塞原因、云模型需外发开关、超预算阻塞、ASR/TTS 接线、fallback 保留注入函数
- [x] `backend/tests/test_api_settings.py`（8 个）：默认状态、保存云配置 → 打开外发后 chat_ready、参数校验、档位与预算、路由、硬件、探测不可达、非法 capability

## 完成标准

- `cd backend && uv run pytest -q`：**184 passed**（含本计划 13 个新测试）
- `cd frontend && pnpm build`：无报错
- 本地服务冒烟：`GET /api/settings/models` 返回 5 项能力与运行时阻塞原因；`GET /api/settings/hardware` 返回架构、内存与推荐模型
- 没有执行 `git init`，没有产生任何 commit

---

## 附：GPU 服务器接入记录（2026-12-29）

- 服务器：`<GPU_HOST>`（SSH 端口 80，root，密钥免密）
- 硬件：NVIDIA L20D 32GB（已占用约 24GB）、124 核、942GB 内存
- 已有服务：
  - **vLLM** `0.0.0.0:8000`，模型 id `qwen3-4b`（`/mnt/workspace/code/agent/models/Qwen3-4B-Instruct-2507`，`max_model_len=4096`）
  - ASR FastAPI `0.0.0.0:8001`（`GET /health`、`POST /transcribe`，非 OpenAI 兼容）
  - TTS 服务（8080 为 code-server，不直接对外）
- 直连 `8000/8001` 从本机超时，只有 80 端口可达 → 用 SSH 隧道：
  `scripts/tunnel.sh`（`ssh -fN -p 80 -L 127.0.0.1:8000:127.0.0.1:8000 root@<GPU_HOST>`）
- 应用配置（已写入 `~/shiyu/shiyu.db` 的 `model_configs`）：
  `llm | openai_compat | http://127.0.0.1:8000/v1 | qwen3-4b`
  `asr | openai_compat | http://127.0.0.1:8001/v1 | whisper-large-v3-turbo`
- 端到端验证：导入示例 Markdown → 快速整理 → `/api/ask` 真实调用 vLLM 并返回引用与 tool_trace → `/api/notes/{id}/review` 真实审查产出 findings（`缓存永远不失效是错误的`）
- `scripts/tunnel.sh` 同时转发 8000（vLLM）与 8001（ASR）

### ASR 接入（2026-12-29 追加）

- 服务器 `/opt/agent_voice/scripts/asr_server.py` 增加 OpenAI 兼容端点（原文件备份为 `asr_server.py.bak.20261229`）：
  - `GET /v1/models`
  - `POST /v1/audio/transcriptions`（`file`、`model`、`response_format`、`language`、`prompt`）→ `verbose_json` 返回带 `start / end` 的分段；`prompt` 作为 faster-whisper 的 `initial_prompt`（热词偏置）；原有 `/transcribe` 未改动
  - 重启方式：`kill $(cat logs/asr.pid) && bash scripts/asr_start.sh -d`
- 应用侧：
  - `openai_compat.transcribe` 支持 `prompt`（热词）
  - `runtime.build_runtime` 的 `asr_fn` 每次调用从 `hot_words` 表读热词拼 prompt；`_needs_external` 改为按地址判断（本机回环免外发开关，云 API / 远程地址需要）
  - `wav_duration_bytes` 改为按 RIFF 块解析（兼容 FLLR/LIST 等额外块）
  - 语音笔记 `rel_path` 加时间戳，修复重复上传同一音频的唯一约束冲突
- 验证：`say` 合成中文测试音频 → `POST /api/voice/upload` → 3 段带时间戳转写 → `/api/notes/{id}/transcript` 可读 → `/api/notes/{id}/audio` 200；加入热词（支付回调 / 灰度名单 / 重试逻辑 / 预发 / 产品）后「支付回调的重试逻辑」「灰度名单」转写正确

### 真实模型端到端体验（2026-12-29 追加）

- 流式对话（结合笔记模式）返回针对「缓存永不失效」的纠错回答
- 审查产出 finding → 生成草稿（`缓存不会永远不失效`）→ 确认入库为 `note_type='generated'` 笔记
- 主题重建产出 3 个主题；每日简报生成成功
- TTS 仍未接入：服务器上的 TTS 服务 未暴露 OpenAI 兼容端点

### TTS 接入（2026-12-29 追加）

- 服务器已有 TTS 服务（HAProxy `:8801` → `/HttpService`，自定义协议：Header `Service-Type/User-Id/Request-Id/Sequence-Id/Protocol/Property`，body 为纯文本，返回 JSON 里 `audio` 为 base64 音频；`parameters.aue=0` 返回 WAV，`aue=1` 返回 PCM）
- 服务器音色表 `config/frontend/voices.json` 只有 1 个音色：id `40000`（名字 f47，zero-shot-4，zh）
- 新增桥接服务（用 `httpx`-free 的标准库 `urllib` 调 TTS 桥接）：
  - 代码：`backend/deploy/tts_openai_proxy.py` → 部署到服务器 `/opt/agent_voice/scripts/tts_openai_proxy.py`
  - 启动脚本：`/opt/agent_voice/scripts/tts_proxy_start.sh -d`（端口 `8802`，pid 写 `/opt/agent_voice/logs/tts_proxy.pid`，日志 `tts_proxy.log`）
  - 接口：`GET /health`、`GET /v1/models`（id=`TTS 桥接`）、`POST /v1/audio/speech`（`{model, input, voice?, response_format, speed?}`）
  - 长文本自动按句切块（每块 ≤400 字）逐块合成，再用 `wave` 合并为单个 wav 返回
- 应用侧：`scripts/tunnel.sh` 增加 `8802` 转发；配置 `tts | openai_compat | http://127.0.0.1:8802/v1 | TTS 桥接`
- 验证：`runtime-status` → `tts_ready: true`；`POST /api/tts` 返回 wav（`afinfo`：1ch 24000Hz Int16，4.08s）；480 字长文本合成 65.94s wav，切块合并正常
- 局限：TTS 服务 只有一个音色（40000）；`/api/tts` 目前只提供「文本 → wav 文件」，前端「朗读/播放简报」按钮尚未接上该接口

### TTS 流式播放与前端朗读（2026-12-29 追加）

- **服务器桥接** `tts_openai_proxy.py` 新增 `POST /v1/audio/speech/stream`（SSE）：
  - 调 TTS 桥接 流式协议（`Sequence-Id` 从 1 递增取包，`aue=1` PCM 16-bit LE 24kHz，末包 `index<0` 或 `progress>=1` 结束）
  - 每包发 `data: {"pcm": "<base64>"}`，结束发 `data: [DONE]`；错误发 `data: {"error": "..."}`
  - 长文本按句切块（每块 ≤900 字，TTS 桥接 流式上限 1000），逐块串流
  - 实测：首个分片 0.14s 到达，约 0.6～0.7s 完成（短句）
- **应用后端**：
  - `openai_compat.OpenAICompatAdapter.stream_speech(text, voice, speed)`：POST `{base_url}/audio/speech/stream`，逐行透传 SSE
  - `POST /api/tts/stream`：读取 TTS 配置并返回 `text/event-stream`（未配置返回 503）
- **前端**：
  - `src/lib/tts.ts`：`playTtsStream(text, onState)` — fetch 读 SSE → base64 PCM → `AudioContext` 缓冲队列调度（边收边播）；`useTtsPlayer()` hook（`playing / play / stop`，组件卸载自动停止）
  - 笔记详情 `NoteDetail`：右上角「朗读 / 停止朗读」按钮
  - 简报页 `BriefPage`：每日简报、每周复盘草稿各加「朗读 / 停止」按钮（区分正在播放项）
  - 顺手修复：`.btn-primary` 被 `.btn` 覆盖导致主按钮文字不可见（改为 `.btn.btn-primary`）；`.panel-head` 改为左右布局（标题 + 按钮对齐）
- **验证**：
  - 后端 `POST /api/tts/stream` 真实链路：`event 1 @0.14s → event 10 → DONE @0.71s`
  - 后端测试 193 passed（新增 4 个：`stream_speech` 透传与错误、`/api/tts/stream` 未配置 503、SSE 透传）
  - 前端 vitest 4 passed（新增 `tts.test.ts` 2 个：分片调度 + 停止）；`pnpm build` 通过
  - 无头 Chrome 截图确认：笔记详情页「朗读」按钮、技术审查「审查」按钮、简报页「朗读 / 生成」按钮渲染正常
