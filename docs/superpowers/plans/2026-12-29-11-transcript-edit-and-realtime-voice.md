# 11 · 转写人工编辑 + 全双工实时语音对话

> **状态：已完成**（2026-12-29）。不执行 `git init`，不提交代码。

## 1. 语音笔记转写人工编辑（ASR 不准确时纠正）

- 后端 `voice_notes.update_transcript(conn, note_id, texts)`：按分段顺序更新每段 `text`，同步重算 `notes.body`（空格拼接）与 `updated_at`；非语音笔记或段数不匹配抛 `ValueError`
- 后端 `PUT /api/notes/{note_id}/transcript`（`api_v2.py`）：body `{"texts": ["段1", "段2", ...]}`；成功返回更新后的分段（带 `start_s / end_s`），失败 400
- 前端 `api.updateTranscript(noteId, texts)`
- 前端 `NoteDetail.tsx`：原始转写区块右上角加「编辑文本」按钮 → 每段变为输入框（仍可点时间戳跳转播放）→「保存 / 取消」；保存后刷新 transcript、note、notes 缓存
- 测试：`voice_notes` 2 个（更新成功 / 错长度与非语音）、`api_v2` 1 个（PUT 成功 + 400）
- 实测：对真实语音笔记 #3 调用 PUT → 分段与 `body` 均更新（「重视逻辑」→「重试逻辑」等）

## 2. 全双工实时语音对话

### 前端三个新模块

- `src/lib/vad.ts`：`startVad({ onSpeechStart, onUtterance, onError })` + `useVad()`
  - `getUserMedia`（`echoCancellation / noiseSuppression / autoGainControl` 开启）→ `AudioContext` → `ScriptProcessor` → 降采样到 16k 单声道
  - 能量阈值 VAD（RMS > 0.025）；初始有声立即回调 `onSpeechStart`（用于打断）；静音 700ms 且语音 ≥250ms → 输出 WAV（16k mono 16-bit）；最长 20s 强制切句
  - 静音增益节点（gain=0）接到 destination，避免把麦克风回放出来
- `src/lib/ttsQueue.ts`：`TtsQueue` 类
  - `enqueue(text)`：POST `/api/tts/stream`，解析 SSE `pcm`（base64 24k s16le）→ 同一个 `AudioContext` 按 `nextTime` 排队播放（边收边播）
  - `stop()`：中止全部 fetch、停止所有 source、关闭 AudioContext（打断用）
  - `playing` getter：`currentTime < endedAt`
- 对话页 `ChatPage.tsx` 实时语音模式：
  - 顶部「实时语音对话」按钮（需要 `asr_ready && tts_ready`，否则禁用并提示）；开启后按钮显示当前状态：聆听中… / 识别中… / 思考中… / 回答中…
  - 流程：VAD 切出一句话 → `/api/asr/transcribe` 转写 → 自动发送到流式对话 → 回答增量按句（`。！？!?\n`）或满 60 字切块 → `TtsQueue.enqueue` 流式朗读
  - **打断（barge-in）**：回答中检测到用户说话（`onSpeechStart`）→ 中止 SSE 流 + `ttsQueue.stop()` → 回到聆听；用户继续说会被 VAD 收成新的一句话继续对话
  - 播放结束（`!playing && !streaming`）250ms 轮询自动回到「聆听中」
  - 原有手动按钮（🎤 语音按住说话、朗读回复、发送）保留；实时模式下隐藏手动语音按钮
- 说明：ASR 为整句识别（whisper 非流式），所以是「持续聆听 + 流式回答/朗读 + 可随时打断」；建议戴耳机减少回授

### 测试

- 前端 `ttsQueue.test.ts`（mock AudioContext/fetch）：2 个 PCM 分片调度、`stop()` 停止并释放
- 后端全量：**216 passed**；前端 vitest：**5 passed**；`pnpm build` 通过
- 无头 Chrome 截图：对话页顶部「朗读回复」勾选 + 「实时语音对话」按钮 + 底部 🎤 语音按钮渲染正常
