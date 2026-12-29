# 05 · 语音链路 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法跟踪进度。
> **注意：不执行 `git init`，不提交代码。**

**目标：** 实现「上传/录制音频 → 统一转码 → 带时间戳转写 → 存为语音笔记 → 原文回放 → TTS 播报 → 热词词典 → 音频到期清理」整条链路。

**架构：** 迁移 `005_voice.sql` 建 `audio_assets / transcript_segments / hot_words / tts_cache`；`audio_store.py` 管理音频文件落盘与转码（ffmpeg 可由配置指定，测试用假的 ffmpeg 脚本）；`asr.py` 调用注入的 ASR 函数并把分段写入 `transcript_segments`；`voice_notes.py` 把音频包装成语音笔记（`note_type='voice'`，body 为全文）；`tts.py` 合成并缓存；`hot_words.py` 维护热词；`prune.py` 做 90 天音频清理（保留转写）；`api_voice.py` 暴露接口。

**技术栈：** Python 3.12 + sqlite3 + FastAPI（UploadFile / FileResponse）+ ffmpeg（外部二进制，缺失时给出明确错误）+ pytest。

**依赖：** `python-multipart`（FastAPI 表单上传需要）。在 `backend/pyproject.toml` 增加 `"python-multipart>=0.0.9"`。

**前置：** 计划 01~04 已完成。

---

## 文件结构

```
backend/
  migrations/
    005_voice.sql          # audio_assets / transcript_segments / hot_words / tts_cache
  app/
    audio_store.py         # 音频落盘、转码、路径解析
    asr.py                 # 带时间戳转写落库
    voice_notes.py         # 音频 → 语音笔记
    tts.py                 # TTS 合成 + 缓存
    hot_words.py           # 热词词典
    prune.py               # 90 天音频清理
    api_voice.py           # /api/voice/upload、/api/audio/{id}、/api/tts、/api/hot-words
    main.py                # 修改：注册路由
  tests/
    test_audio_store.py
    test_asr.py
    test_voice_notes.py
    test_tts.py
    test_hot_words.py
    test_prune.py
    test_api_voice.py
```

---

## 任务 1：迁移与音频资产存储

**文件：**
- 创建：`backend/migrations/005_voice.sql`
- 创建：`backend/app/audio_store.py`
- 修改：`backend/pyproject.toml`
- 测试：`backend/tests/test_audio_store.py`

- [ ] **步骤 1：修改 `backend/pyproject.toml`，dependencies 增加 `"python-multipart>=0.0.9"`**

- [ ] **步骤 2：创建 `backend/migrations/005_voice.sql`**

```sql
CREATE TABLE IF NOT EXISTS audio_assets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id INTEGER REFERENCES notes(id) ON DELETE CASCADE,
  file_path TEXT NOT NULL,
  original_name TEXT,
  mime TEXT,
  duration_s REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  expires_at TEXT
);

CREATE TABLE IF NOT EXISTS transcript_segments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  audio_id INTEGER REFERENCES audio_assets(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  start_s REAL NOT NULL,
  end_s REAL NOT NULL,
  text TEXT NOT NULL,
  UNIQUE(note_id, idx)
);

CREATE TABLE IF NOT EXISTS hot_words (
  word TEXT PRIMARY KEY,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tts_cache (
  text_hash TEXT NOT NULL,
  voice TEXT NOT NULL,
  file_path TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (text_hash, voice)
);

CREATE INDEX IF NOT EXISTS idx_segments_note ON transcript_segments(note_id);
CREATE INDEX IF NOT EXISTS idx_audio_note ON audio_assets(note_id);
```

- [ ] **步骤 3：创建 `backend/app/audio_store.py`**

```python
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

from .capabilities import ModelError


class AudioToolError(ModelError):
    """转码工具缺失或执行失败。"""


def audio_dir(data_dir: Path) -> Path:
    return data_dir / "audio"


def save_audio_bytes(data_dir: Path, data: bytes, suffix: str = ".bin") -> Path:
    """把上传的原始音频按内容哈希落盘，返回路径。"""
    digest = hashlib.sha256(data).hexdigest()[:32]
    target_dir = audio_dir(data_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{digest}{suffix}"
    path.write_bytes(data)
    return path


def transcode_to_wav(
    src: Path,
    dst: Path,
    *,
    ffmpeg_bin: str = "ffmpeg",
    timeout: float = 120.0,
) -> Path:
    """用 ffmpeg 统一转成 16k 单声道 wav（ASR 统一输入格式）。"""
    if shutil.which(ffmpeg_bin) is None and not Path(ffmpeg_bin).exists():
        raise AudioToolError(f"ffmpeg not found: {ffmpeg_bin}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(src),
        "-ar",
        "16000",
        "-ac",
        "1",
        "-f",
        "wav",
        str(dst),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AudioToolError(str(exc)) from exc
    if proc.returncode != 0:
        raise AudioToolError(f"ffmpeg failed: {proc.stderr[-300:]}")
    return dst


def wav_duration_seconds(path: Path) -> float:
    """从 wav header 读取时长；不是 wav 或读不到返回 0。"""
    try:
        data = path.read_bytes()[:44]
        if len(data) < 44 or data[:4] != b"RIFF":
            return 0.0
        byte_rate = int.from_bytes(data[28:32], "little")
        data_size = int.from_bytes(data[40:44], "little")
        if byte_rate == 0:
            return 0.0
        return round(data_size / byte_rate, 2)
    except OSError:
        return 0.0
```

- [ ] **步骤 4：编写 `backend/tests/test_audio_store.py`**

```python
import struct

import pytest

from app import audio_store
from app.audio_store import AudioToolError


def test_save_audio_bytes_is_content_addressed(tmp_path):
    p1 = audio_store.save_audio_bytes(tmp_path, b"abc", ".wav")
    p2 = audio_store.save_audio_bytes(tmp_path, b"abc", ".wav")

    assert p1 == p2
    assert p1.read_bytes() == b"abc"
    assert p1.parent == tmp_path / "audio"


def test_transcode_to_wav_uses_ffmpeg(tmp_path):
    called = {}
    fake = tmp_path / "fake_ffmpeg.sh"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        "for last; do :; done\n"
        "cp \"$3\" \"$last\"\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    src = tmp_path / "in.webm"
    src.write_bytes(b"raw-audio")
    dst = tmp_path / "out.wav"

    audio_store.transcode_to_wav(src, dst, ffmpeg_bin=str(fake))

    assert dst.read_bytes() == b"raw-audio"


def test_transcode_missing_ffmpeg_raises(tmp_path):
    with pytest.raises(AudioToolError):
        audio_store.transcode_to_wav(
            tmp_path / "a.webm", tmp_path / "b.wav", ffmpeg_bin=str(tmp_path / "nope")
        )


def test_wav_duration_seconds(tmp_path):
    # 标准 16k 单声道 16-bit wav 头：byte_rate=32000，data_size=32000 → 1 秒
    header = b"RIFF" + struct.pack("<I", 36 + 32000) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16
    ) + b"data" + struct.pack("<I", 32000)
    path = tmp_path / "a.wav"
    path.write_bytes(header + b"\x00" * 32000)

    assert audio_store.wav_duration_seconds(path) == 1.0
    assert audio_store.wav_duration_seconds(tmp_path / "missing.wav") == 0.0
```

（注：假 ffmpeg 脚本应取最后一个参数作为输出路径：改用 `for last; do :; done; cp "$3" "$last"`，避免依赖参数位置。）

- [ ] **步骤 5：运行测试**

运行：
```bash
cd backend && uv sync && uv run pytest tests/test_audio_store.py -v
```
预期：4 个测试 PASS。

---

## 任务 2：带时间戳转写落库

**文件：**
- 创建：`backend/app/asr.py`
- 测试：`backend/tests/test_asr.py`

- [ ] **步骤 1：创建 `backend/app/asr.py`**

```python
from __future__ import annotations

import sqlite3
from typing import Callable

from .capabilities import ASRResult

ASRFn = Callable[[bytes, str], ASRResult]


def save_segments(
    conn: sqlite3.Connection,
    note_id: int,
    audio_id: int | None,
    result: ASRResult,
) -> int:
    """把 ASR 分段写入 transcript_segments（先删该笔记旧分段）。返回写入条数。"""
    conn.execute("DELETE FROM transcript_segments WHERE note_id = ?", (note_id,))
    conn.executemany(
        "INSERT INTO transcript_segments (note_id, audio_id, idx, start_s, end_s, text) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            (note_id, audio_id, i, float(seg.start), float(seg.end), seg.text.strip())
            for i, seg in enumerate(result.segments)
        ],
    )
    return len(result.segments)


def list_segments(conn: sqlite3.Connection, note_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT idx, start_s, end_s, text FROM transcript_segments "
        "WHERE note_id = ? ORDER BY idx",
        (note_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def transcribe(
    audio_bytes: bytes,
    *,
    filename: str,
    asr_fn: ASRFn,
) -> ASRResult:
    """调用注入的 ASR 函数；空音频或空结果直接报错。"""
    if not audio_bytes:
        raise ValueError("empty audio")
    result = asr_fn(audio_bytes, filename)
    if not result.text and not result.segments:
        raise ValueError("asr returned empty result")
    if not result.segments and result.text:
        result.segments = []
    return result


def segment_text_at(segments: list[dict], seconds: float) -> dict | None:
    """回放联动：给定播放时间，返回所在分段（用于高亮）。"""
    for seg in segments:
        if float(seg["start_s"]) <= seconds < max(float(seg["end_s"]), float(seg["start_s"]) + 0.01):
            return seg
    return None
```

- [ ] **步骤 2：编写 `backend/tests/test_asr.py`**

```python
import pytest

from app import asr, db
from app.capabilities import ASRResult, ASRSegment


def _conn(tmp_path):
    conn = db.connect(tmp_path / "a.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, note_type,
               word_count, file_mtime, updated_at)
           VALUES (1, 1, 'v.md', 'h', '语音笔记', 'voice', 0, 0, 'now')"""
    )
    conn.commit()
    return conn


def test_save_segments_and_list(tmp_path):
    conn = _conn(tmp_path)
    result = ASRResult(
        segments=[
            ASRSegment(0.0, 4.0, "就是下周要上线嘛"),
            ASRSegment(4.0, 12.5, "支付回调重试还没验证"),
        ],
        text="就是下周要上线嘛支付回调重试还没验证",
    )

    count = asr.save_segments(conn, 1, None, result)

    assert count == 2
    segs = asr.list_segments(conn, 1)
    assert [(s["start_s"], s["end_s"]) for s in segs] == [(0.0, 4.0), (4.0, 12.5)]
    assert segs[1]["text"] == "支付回调重试还没验证"


def test_save_segments_replaces_old(tmp_path):
    conn = _conn(tmp_path)
    asr.save_segments(conn, 1, None, ASRResult(segments=[ASRSegment(0, 1, "旧")], text="旧"))
    asr.save_segments(conn, 1, None, ASRResult(segments=[ASRSegment(0, 1, "新")], text="新"))

    assert len(asr.list_segments(conn, 1)) == 1
    assert asr.list_segments(conn, 1)[0]["text"] == "新"


def test_transcribe_validates_input():
    result = asr.transcribe(
        b"audio",
        filename="a.wav",
        asr_fn=lambda data, name: ASRResult(segments=[], text="你好"),
    )
    assert result.text == "你好"

    with pytest.raises(ValueError):
        asr.transcribe(b"", filename="a.wav", asr_fn=lambda d, n: result)

    with pytest.raises(ValueError):
        asr.transcribe(
            b"audio",
            filename="a.wav",
            asr_fn=lambda d, n: ASRResult(segments=[], text=""),
        )


def test_segment_text_at_highlights_playback():
    segments = [
        {"idx": 0, "start_s": 0.0, "end_s": 4.0, "text": "一"},
        {"idx": 1, "start_s": 4.0, "end_s": 12.5, "text": "二"},
    ]
    assert asr.segment_text_at(segments, 1.2)["idx"] == 0
    assert asr.segment_text_at(segments, 4.0)["idx"] == 1
    assert asr.segment_text_at(segments, 99.0) is None
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_asr.py -v
```
预期：4 个测试 PASS。

---

## 任务 3：音频 → 语音笔记

**文件：**
- 创建：`backend/app/voice_notes.py`
- 测试：`backend/tests/test_voice_notes.py`

- [ ] **步骤 1：创建 `backend/app/voice_notes.py`**

```python
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import asr, audio_store
from .capabilities import ASRResult

AUDIO_RETENTION_DAYS = 90


@dataclass
class VoiceNote:
    note_id: int
    audio_id: int
    audio_path: str
    duration_s: float
    segment_count: int


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _safe_title(filename: str) -> str:
    stem = Path(filename).stem.strip()
    return stem or "语音笔记"


def create_voice_note(
    conn: sqlite3.Connection,
    data_dir: Path,
    *,
    audio_bytes: bytes,
    filename: str,
    result: ASRResult,
    duration_s: float = 0.0,
    source_id: int | None = None,
) -> VoiceNote:
    """把一次转写结果落成语音笔记：notes 一行 + audio_assets 一行 + transcript_segments。"""
    now = _now()
    expires_at = _iso(now + timedelta(days=AUDIO_RETENTION_DAYS))
    suffix = Path(filename).suffix or ".bin"
    audio_path = audio_store.save_audio_bytes(data_dir, audio_bytes, suffix)

    full_text = result.text.strip()
    cur = conn.execute(
        """INSERT INTO notes (source_id, rel_path, file_hash, title, note_type, body,
               word_count, file_mtime, created_at, updated_at, deep_status)
           VALUES (?, ?, ?, ?, 'voice', ?, ?, ?, ?, ?, 'pending')""",
        (
            1,
            f"voice/{audio_path.name}",
            audio_path.name,
            _safe_title(filename),
            full_text,
            len(full_text),
            now.timestamp(),
            _iso(now),
            _iso(now),
        ),
    )
    note_id = int(cur.lastrowid)

    cur = conn.execute(
        "INSERT INTO audio_assets (note_id, file_path, original_name, duration_s, created_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (note_id, str(audio_path), filename, duration_s, _iso(now), expires_at),
    )
    audio_id = int(cur.lastrowid)

    seg_count = asr.save_segments(conn, note_id, audio_id, result)
    conn.commit()
    return VoiceNote(
        note_id=note_id,
        audio_id=audio_id,
        audio_path=str(audio_path),
        duration_s=duration_s,
        segment_count=seg_count,
    )


def get_transcript(conn: sqlite3.Connection, note_id: int) -> list[dict] | None:
    """返回转写分段（含回放时间点）；非语音笔记返回 None。"""
    row = conn.execute("SELECT note_type FROM notes WHERE id = ?", (note_id,)).fetchone()
    if row is None or row["note_type"] != "voice":
        return None
    return asr.list_segments(conn, note_id)


def get_audio_asset(conn: sqlite3.Connection, note_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM audio_assets WHERE note_id = ? ORDER BY id DESC LIMIT 1", (note_id,)
    ).fetchone()
    return dict(row) if row else None
```

- [ ] **步骤 2：编写 `backend/tests/test_voice_notes.py`**

```python
from app import db, voice_notes
from app.capabilities import ASRResult, ASRSegment


def _conn(tmp_path):
    conn = db.connect(tmp_path / "v.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.commit()
    return conn


def _result():
    return ASRResult(
        segments=[
            ASRSegment(0.0, 4.0, "就是下周要上线嘛"),
            ASRSegment(4.0, 12.5, "支付回调重试还没验证"),
        ],
        text="就是下周要上线嘛 支付回调重试还没验证",
    )


def test_create_voice_note_writes_note_audio_segments(tmp_path):
    conn = _conn(tmp_path)

    note = voice_notes.create_voice_note(
        conn,
        tmp_path,
        audio_bytes=b"raw-audio",
        filename="上线风险.m4a",
        result=_result(),
        duration_s=12.5,
    )

    row = conn.execute("SELECT * FROM notes WHERE id = ?", (note.note_id,)).fetchone()
    assert row["title"] == "上线风险"
    assert row["note_type"] == "voice"
    assert "支付回调" in row["body"]

    asset = conn.execute("SELECT * FROM audio_assets WHERE id = ?", (note.audio_id,)).fetchone()
    assert asset["duration_s"] == 12.5
    assert asset["expires_at"] is not None
    assert asset["file_path"] == note.audio_path

    segs = voice_notes.get_transcript(conn, note.note_id)
    assert [s["text"] for s in segs] == ["就是下周要上线嘛", "支付回调重试还没验证"]
    assert segs[1]["start_s"] == 4.0


def test_get_transcript_returns_none_for_markdown(tmp_path):
    conn = _conn(tmp_path)
    conn.execute(
        """INSERT INTO notes (id, source_id, rel_path, file_hash, title, note_type,
               word_count, file_mtime, updated_at)
           VALUES (9, 1, 'a.md', 'h', 'MD', 'markdown', 0, 0, 'now')"""
    )
    assert voice_notes.get_transcript(conn, 9) is None


def test_get_audio_asset(tmp_path):
    conn = _conn(tmp_path)
    note = voice_notes.create_voice_note(
        conn, tmp_path, audio_bytes=b"x", filename="a.wav", result=_result()
    )
    asset = voice_notes.get_audio_asset(conn, note.note_id)
    assert asset["original_name"] == "a.wav"
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_voice_notes.py -v
```
预期：3 个测试 PASS。

---

## 任务 4：TTS 合成与缓存

**文件：**
- 创建：`backend/app/tts.py`
- 测试：`backend/tests/test_tts.py`

- [ ] **步骤 1：创建 `backend/app/tts.py`**

```python
from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .capabilities import TTSResult

TTSFn = Callable[[str, str | None], TTSResult]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def synthesize(
    conn: sqlite3.Connection,
    data_dir: Path,
    text: str,
    *,
    voice: str | None = None,
    tts_fn: TTSFn,
) -> Path:
    """合成语音并缓存：同一文本 + 音色只合成一次。返回音频文件路径。"""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    voice_key = voice or ""
    row = conn.execute(
        "SELECT file_path FROM tts_cache WHERE text_hash = ? AND voice = ?",
        (digest, voice_key),
    ).fetchone()
    if row is not None and Path(row["file_path"]).exists():
        return Path(row["file_path"])

    result = tts_fn(text, voice)
    cache_dir = data_dir / "tts"
    cache_dir.mkdir(parents=True, exist_ok=True)
    suffix = ".wav" if result.content_type == "audio/wav" else ".bin"
    path = cache_dir / f"{digest[:32]}{suffix}"
    path.write_bytes(result.audio)
    conn.execute(
        "INSERT INTO tts_cache (text_hash, voice, file_path, created_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(text_hash, voice) DO UPDATE SET file_path = excluded.file_path",
        (digest, voice_key, str(path), _now()),
    )
    conn.commit()
    return path
```

- [ ] **步骤 2：编写 `backend/tests/test_tts.py`**

```python
from app import db, tts
from app.capabilities import TTSResult


def _conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.run_migrations(conn)
    return conn


def test_synthesize_writes_and_caches(tmp_path):
    conn = _conn(tmp_path)
    calls = []

    def fake_tts(text, voice):
        calls.append((text, voice))
        return TTSResult(audio=b"RIFF", content_type="audio/wav")

    p1 = tts.synthesize(conn, tmp_path, "今日简报", tts_fn=fake_tts)
    p2 = tts.synthesize(conn, tmp_path, "今日简报", tts_fn=fake_tts)

    assert p1 == p2
    assert p1.read_bytes() == b"RIFF"
    assert len(calls) == 1


def test_synthesize_different_voice_refetches(tmp_path):
    conn = _conn(tmp_path)
    calls = []

    def fake_tts(text, voice):
        calls.append(voice)
        return TTSResult(audio=b"x", content_type="audio/wav")

    tts.synthesize(conn, tmp_path, "你好", voice="a", tts_fn=fake_tts)
    tts.synthesize(conn, tmp_path, "你好", voice="b", tts_fn=fake_tts)

    assert calls == ["a", "b"]


def test_synthesize_regenerates_when_file_missing(tmp_path):
    conn = _conn(tmp_path)
    calls = []

    def fake_tts(text, voice):
        calls.append(text)
        return TTSResult(audio=b"x", content_type="audio/wav")

    path = tts.synthesize(conn, tmp_path, "你好", tts_fn=fake_tts)
    path.unlink()
    tts.synthesize(conn, tmp_path, "你好", tts_fn=fake_tts)

    assert len(calls) == 2
```

- [ ] **步骤 3：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_tts.py -v
```
预期：3 个测试 PASS。

---

## 任务 5：热词词典与音频清理

**文件：**
- 创建：`backend/app/hot_words.py`
- 创建：`backend/app/prune.py`
- 测试：`backend/tests/test_hot_words.py`
- 测试：`backend/tests/test_prune.py`

- [ ] **步骤 1：创建 `backend/app/hot_words.py`**

```python
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def list_hot_words(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT word FROM hot_words ORDER BY created_at, word"
    ).fetchall()
    return [r["word"] for r in rows]


def add_hot_word(conn: sqlite3.Connection, word: str) -> bool:
    word = word.strip()
    if not word:
        return False
    cur = conn.execute(
        "INSERT OR IGNORE INTO hot_words (word, created_at) VALUES (?, ?)", (word, _now())
    )
    conn.commit()
    return cur.rowcount > 0


def remove_hot_word(conn: sqlite3.Connection, word: str) -> bool:
    cur = conn.execute("DELETE FROM hot_words WHERE word = ?", (word.strip(),))
    conn.commit()
    return cur.rowcount > 0


def build_prompt(conn: sqlite3.Connection) -> str:
    """拼成 ASR 热词提示串（空格分隔），供本地或云端 ASR 偏置使用。"""
    return " ".join(list_hot_words(conn))
```

- [ ] **步骤 2：创建 `backend/app/prune.py`**

```python
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _now() -> datetime:
    return datetime.now(timezone.utc)


def prune_expired_audio(
    conn: sqlite3.Connection, *, now: datetime | None = None, delete_files: bool = True
) -> int:
    """删除过期音频：清 audio_assets.file_path 并删磁盘文件，转写与笔记保留。"""
    current = now or _now()
    rows = conn.execute(
        "SELECT id, file_path FROM audio_assets WHERE expires_at IS NOT NULL AND expires_at <= ?",
        (current.isoformat(timespec="seconds"),),
    ).fetchall()
    count = 0
    for r in rows:
        if delete_files:
            try:
                Path(r["file_path"]).unlink(missing_ok=True)
            except OSError:
                pass
        conn.execute(
            "UPDATE audio_assets SET file_path = '', expires_at = NULL WHERE id = ?", (r["id"],)
        )
        count += 1
    conn.commit()
    return count
```

- [ ] **步骤 3：编写 `backend/tests/test_hot_words.py` 与 `backend/tests/test_prune.py`**

```python
# backend/tests/test_hot_words.py
from app import db, hot_words


def _conn(tmp_path):
    conn = db.connect(tmp_path / "h.db")
    db.run_migrations(conn)
    return conn


def test_add_list_remove_hot_words(tmp_path):
    conn = _conn(tmp_path)
    assert hot_words.add_hot_word(conn, "支付回调") is True
    assert hot_words.add_hot_word(conn, "支付回调") is False
    assert hot_words.add_hot_word(conn, "  ") is False
    assert hot_words.list_hot_words(conn) == ["支付回调"]
    assert hot_words.remove_hot_word(conn, "支付回调") is True
    assert hot_words.list_hot_words(conn) == []


def test_build_prompt_joins_words(tmp_path):
    conn = _conn(tmp_path)
    hot_words.add_hot_word(conn, "拾语")
    hot_words.add_hot_word(conn, "灰度名单")
    assert hot_words.build_prompt(conn) == "拾语 灰度名单"
```

```python
# backend/tests/test_prune.py
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import db, voice_notes
from app.capabilities import ASRResult, ASRSegment
from app.prune import prune_expired_audio


def _conn(tmp_path):
    conn = db.connect(tmp_path / "p.db")
    db.run_migrations(conn)
    conn.execute("INSERT INTO sources (id, path) VALUES (1, '/v')")
    conn.commit()
    return conn


def test_prune_expired_audio_keeps_transcript(tmp_path):
    conn = _conn(tmp_path)
    note = voice_notes.create_voice_note(
        conn,
        tmp_path,
        audio_bytes=b"raw",
        filename="a.wav",
        result=ASRResult(segments=[ASRSegment(0, 1, "一句话")], text="一句话"),
    )
    future = datetime.now(timezone.utc) + timedelta(days=91)

    removed = prune_expired_audio(conn, now=future)

    assert removed == 1
    asset = conn.execute("SELECT file_path FROM audio_assets WHERE note_id = ?", (note.note_id,)).fetchone()
    assert asset["file_path"] == ""
    assert not Path(note.audio_path).exists()
    segs = voice_notes.get_transcript(conn, note.note_id)
    assert segs[0]["text"] == "一句话"


def test_prune_keeps_unexpired_audio(tmp_path):
    conn = _conn(tmp_path)
    voice_notes.create_voice_note(
        conn, tmp_path, audio_bytes=b"raw", filename="a.wav",
        result=ASRResult(segments=[ASRSegment(0, 1, "x")], text="x"),
    )

    assert prune_expired_audio(conn) == 0
```

- [ ] **步骤 4：运行测试**

运行：
```bash
cd backend && uv run pytest tests/test_hot_words.py tests/test_prune.py -v
```
预期：4 个测试 PASS。

---

## 任务 6：语音 API 接入

**文件：**
- 创建：`backend/app/api_voice.py`
- 修改：`backend/app/main.py`
- 测试：`backend/tests/test_api_voice.py`

**说明：** ASR / TTS 函数通过 `app.state.asr_fn` / `app.state.tts_fn` 注入（模型层接线时设置）；未注入时接口返回 503 并给出说明，不影响其他功能。

- [ ] **步骤 1：创建 `backend/app/api_voice.py`**

```python
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import audio_store, db, hot_words, tts, voice_notes

router = APIRouter(prefix="/api")


def _conn(request: Request):
    return db.connect(request.app.state.settings.db_path)


class TTSRequest(BaseModel):
    text: str
    voice: str | None = None


class HotWordRequest(BaseModel):
    word: str


@router.post("/voice/upload")
async def upload_voice(
    request: Request,
    file: UploadFile = File(...),
    transcode: bool = Form(False),
):
    asr_fn = getattr(request.app.state, "asr_fn", None)
    if asr_fn is None:
        raise HTTPException(status_code=503, detail="asr not configured")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty audio file")

    cfg = request.app.state.settings
    filename = file.filename or "audio.bin"
    duration = 0.0
    if transcode:
        src = audio_store.save_audio_bytes(cfg.data_dir, data, Path(filename).suffix or ".bin")
        dst = src.with_suffix(".wav")
        try:
            audio_store.transcode_to_wav(src, dst)
        except audio_store.AudioToolError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        data = dst.read_bytes()
        filename = dst.name
        duration = audio_store.wav_duration_seconds(dst)

    conn = _conn(request)
    try:
        result = asr_fn(data, filename)
        note = voice_notes.create_voice_note(
            conn,
            cfg.data_dir,
            audio_bytes=data,
            filename=filename,
            result=result,
            duration_s=duration,
        )
        return {
            "note_id": note.note_id,
            "audio_id": note.audio_id,
            "duration_s": note.duration_s,
            "segment_count": note.segment_count,
        }
    finally:
        conn.close()


@router.get("/notes/{note_id}/transcript")
def get_transcript(request: Request, note_id: int):
    conn = _conn(request)
    try:
        segments = voice_notes.get_transcript(conn, note_id)
        if segments is None:
            raise HTTPException(status_code=404, detail="not a voice note")
        asset = voice_notes.get_audio_asset(conn, note_id)
        return {
            "note_id": note_id,
            "segments": segments,
            "has_audio": bool(asset and asset["file_path"] and Path(asset["file_path"]).exists()),
        }
    finally:
        conn.close()


@router.get("/notes/{note_id}/audio")
def get_audio(request: Request, note_id: int):
    conn = _conn(request)
    try:
        asset = voice_notes.get_audio_asset(conn, note_id)
        if asset is None or not asset["file_path"] or not Path(asset["file_path"]).exists():
            raise HTTPException(status_code=404, detail="audio not found")
        return FileResponse(asset["file_path"], media_type=asset.get("mime") or "audio/wav")
    finally:
        conn.close()


@router.post("/tts")
def synthesize(request: Request, body: TTSRequest):
    tts_fn = getattr(request.app.state, "tts_fn", None)
    if tts_fn is None:
        raise HTTPException(status_code=503, detail="tts not configured")
    cfg = request.app.state.settings
    conn = _conn(request)
    try:
        path = tts.synthesize(conn, cfg.data_dir, body.text, voice=body.voice, tts_fn=tts_fn)
        return {"path": str(path), "url": f"/api/tts/{path.name}", "text": body.text}
    finally:
        conn.close()


@router.get("/tts/{name}")
def get_tts_file(request: Request, name: str):
    path = request.app.state.settings.data_dir / "tts" / Path(name).name
    if not path.exists():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path, media_type="audio/wav")


@router.get("/hot-words")
def list_hot_words(request: Request):
    conn = _conn(request)
    try:
        return hot_words.list_hot_words(conn)
    finally:
        conn.close()


@router.post("/hot-words")
def add_hot_word(request: Request, body: HotWordRequest):
    conn = _conn(request)
    try:
        added = hot_words.add_hot_word(conn, body.word)
        return {"added": added, "words": hot_words.list_hot_words(conn)}
    finally:
        conn.close()


@router.delete("/hot-words/{word}")
def remove_hot_word(request: Request, word: str):
    conn = _conn(request)
    try:
        removed = hot_words.remove_hot_word(conn, word)
        return {"removed": removed, "words": hot_words.list_hot_words(conn)}
    finally:
        conn.close()
```

- [ ] **步骤 2：修改 `backend/app/main.py`**

在 import 区增加：
```python
from .api_voice import router as voice_router
```

在 `create_app` 内、`app.include_router(organize_router)` 之后增加：
```python
    app.include_router(voice_router)
```



在 import 区增加：
```python
from .api_voice import router as voice_router
```

在 `create_app` 内、`app.include_router(organize_router)` 之后增加：
```python
    app.include_router(voice_router)
```

- [ ] **步骤 3：编写 `backend/tests/test_api_voice.py`**

```python
import pytest

from app.capabilities import ASRResult, ASRSegment, TTSResult


@pytest.fixture
def voice_client(client):
    app = client.app
    app.state.asr_fn = lambda data, name: ASRResult(
        segments=[ASRSegment(0.0, 4.0, "支付回调重试还没验证")],
        text="支付回调重试还没验证",
    )
    app.state.tts_fn = lambda text, voice: TTSResult(audio=b"RIFF", content_type="audio/wav")
    return client


def test_upload_voice_creates_voice_note(voice_client):
    r = voice_client.post(
        "/api/voice/upload",
        files={"file": ("上线风险.wav", b"raw-audio", "audio/wav")},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["segment_count"] == 1

    transcript = voice_client.get(f"/api/notes/{body['note_id']}/transcript").json()
    assert transcript["segments"][0]["text"] == "支付回调重试还没验证"
    assert transcript["has_audio"] is True

    audio = voice_client.get(f"/api/notes/{body['note_id']}/audio")
    assert audio.status_code == 200
    assert audio.content == b"raw-audio"


def test_upload_voice_requires_asr(client):
    r = client.post(
        "/api/voice/upload",
        files={"file": ("a.wav", b"raw", "audio/wav")},
    )
    assert r.status_code == 503


def test_upload_voice_rejects_empty_audio(voice_client):
    r = voice_client.post(
        "/api/voice/upload",
        files={"file": ("a.wav", b"", "audio/wav")},
    )
    assert r.status_code == 400


def test_tts_endpoint_caches_file(voice_client):
    r1 = voice_client.post("/api/tts", json={"text": "今日简报"})
    assert r1.status_code == 200
    url = r1.json()["url"]
    r2 = voice_client.get(url)
    assert r2.status_code == 200
    assert r2.content == b"RIFF"


def test_tts_requires_tts_fn(client):
    assert client.post("/api/tts", json={"text": "x"}).status_code == 503


def test_hot_words_crud_endpoints(client):
    assert client.get("/api/hot-words").json() == []
    assert client.post("/api/hot-words", json={"word": "支付回调"}).json()["added"] is True
    assert client.get("/api/hot-words").json() == ["支付回调"]
    assert client.delete("/api/hot-words/支付回调").json()["removed"] is True
    assert client.get("/api/hot-words").json() == []


def test_transcript_404_for_missing_note(client):
    assert client.get("/api/notes/9999/transcript").status_code == 404
```

- [ ] **步骤 4：运行全部测试**

运行：
```bash
cd backend && uv run pytest -v
```
预期：计划 01~05 全部测试 PASS（9 + 18 + 36 + 27 + 本计划 25）。

---

## 完成标准

- `cd backend && uv run pytest -v` 全部 PASS；
- 迁移 `005_voice.sql` 建好 `audio_assets / transcript_segments / hot_words / tts_cache`；
- 音频按内容哈希落盘；ffmpeg 转码统一输出 16k 单声道 wav；ffmpeg 缺失时报错清晰；
- 转写分段写入 `transcript_segments`（含 `start_s / end_s`），支持按播放时间定位当前分段（回放高亮）；
- 音频上传自动生成 `note_type='voice'` 的笔记，body 为全文；
- TTS 同文本 + 音色只合成一次并缓存；
- 热词词典增删查与提示串拼接；
- 90 天音频清理只删文件、保留转写；
- API：`POST /api/voice/upload`、`GET /api/notes/{id}/transcript`、`GET /api/notes/{id}/audio`、`POST /api/tts`、`GET /api/tts/{name}`、`GET/POST/DELETE /api/hot-words`；
- 没有执行 `git init`，没有产生任何 commit。
