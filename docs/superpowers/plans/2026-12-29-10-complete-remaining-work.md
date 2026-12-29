# 10 · 补齐剩余工作（Embedding 接线 / 多源输入 / 导出备份 / 定时任务 / 审批 / 待审查）

> **状态：已完成**（2026-12-29）。不执行 `git init`，不提交代码。

按「缺口清单」逐项补齐以下 10 项：

## 1. Embedding 接线（真实语义向量检索）

- 服务器 `/opt/agent_voice/scripts/embed_server.py`（CPU，bge-small-zh-v1.5，端口 8003）：`GET /health`、`GET /v1/models`、`POST /v1/embeddings`（CLS pooling + L2 归一化，512 维）
- 模型来自 ModelScope：`/opt/agent_voice/models/bge-small-zh-v1.5`；启动脚本 `/opt/agent_voice/scripts/embed_start.sh -d`
- `scripts/tunnel.sh` 增加 8003 转发
- `runtime.py`：`Runtime` 增加 `embed_fn`、`ocr_fn`；`build_runtime` 读 `Capability.EMBEDDING` / `Capability.OCR` 组装；`apply_runtime` 写入 `app.state`
- `organize.fast_organize` 增加 `force=True`（换 embedding 模型后重跑全部笔记）；`api_organize` 传入 `embed_fn` 与 `embedding_model`，并返回 `embedding_enabled`
- `POST /api/search`：有 `embed_fn` 时走 `hybrid_search`（FTS + 向量 RRF），否则纯关键词
- 验证：`PUT /api/settings/models/embedding` → `POST /api/organize/fast {"force": true}` → `chunks_embedded: 3`，`embedding_enabled: true`；`POST /api/settings/probe` 返回 `embedding_dim: 512`

## 2. 图片 OCR 上传

- `backend/app/api_images.py`：`POST /api/images/upload`（multipart）→ `ocr_fn` → 图片存 `data_dir/images/` → 生成 `note_type='image'` 笔记
- 未配置 OCR 返回 503；空文件 400

## 3. 导出 Markdown 与本地备份

- `backend/app/exporter.py`：`export_markdown(conn, dir)` 按 `0001-标题.md` 导出全部笔记（带 frontmatter）；`backup(conn, db_path, dir)` 复制 `shiyu.db` + 导出 `notes/` 到带时间戳目录
- `backend/app/api_data.py`：`POST /api/export`、`POST /api/backup`

## 4. 定时任务

- `backend/app/scheduler.py`：`get_schedule / set_schedule`（`app_state` 键 `sched:*`，默认每日 08:00、每周日 20:00 开启）；`due_daily / due_weekly / run_due`；`start_scheduler` 后台 asyncio 循环（30s 一次）
- `main.py` lifespan 启动调度任务、关闭时取消
- `api_settings.py`：`GET/PUT /api/settings/schedule`

## 5. 待审查队列与批量审查

- `api_v2.py`：`GET /api/review/queue`（技术笔记 + 是否已审 + 未处理问题数）、`POST /api/review/batch`
- 前端笔记库新增「待审查」tab：列出队列、全部审查 / 审查未审项、显示待处理数量

## 6. 审批中心

- 前端 `ApprovalsPage.tsx`（路由 `/approvals`，导航「审批」）：待审批列表（批准 / 拒绝）+ 最近处理记录

## 7. 录音与图片上传入口

- `frontend/src/lib/recorder.ts`：`useRecorder`（MediaRecorder → File 回调）
- 工作台「快速记录」区：开始/停止录音（计时）、上传音频（转码）、上传图片（OCR）

## 8. 设置页补全

- 任务路由（轻任务 / 重任务，默认 / 本地 / 当前配置 → `PUT /api/settings/routes`）
- 定时任务（每日 / 每周开关与时间）
- 数据与备份（绝对路径 + 导出 Markdown / 立即备份）
- 本地模型文件（`GET /api/settings/local-models`：llama-server / GGUF 是否就位、目录、文件列表）

## 9. README

- 根目录 `README.md`：目录结构、隧道与服务端口、首次配置表（LLM/ASR/TTS/Embedding）、页面功能地图、常用命令

## 10. 语音对话（按住说话，轮次式）

- 后端 `POST /api/asr/transcribe`：只转写不建笔记，返回文本与分段（用于对话里的语音输入）
- 前端对话页：🎤 语音按钮（`useRecorder` 录音 → `transcribeAudio` → 自动发送到流式对话）、「朗读回复」开关（回答完成后 `tts.play` 自动朗读）、顶部状态显示「语音对话 · 可用（asr_ready && tts_ready）」
- 说明：这是轮次式语音对话（说完 → 识别 → 回答 → 朗读），不是全双工实时打断；全双工语音仍作为后续条件项

## 11. 文档更新

- 本计划文档 + 规格附录清单同步

---

## 验证

| 检查 | 结果 |
| --- | --- |
| 后端全量测试 `uv run pytest -q` | **213 passed**（新增 20 个：图片上传 3、导出备份 2、定时任务 6、审查队列/批量 2、本地模型/定时设置 2、runtime embed/ocr 2、force reindex 1、ASR 仅转写 2） |
| 前端 `pnpm test` | 4 passed |
| 前端 `pnpm build` | 通过 |
| 真实服务 | `chat_ready/asr_ready/tts_ready = true`；`embedding` 已配置 `http://127.0.0.1:8003/v1`、语义搜索与混合检索可用；导出 5 篇、备份含 `shiyu.db` + `notes/` |
| 截图 | 设置页新街区（任务路由、定时任务、数据与备份、本地模型文件）渲染正常 |
